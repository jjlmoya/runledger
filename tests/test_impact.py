import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from link_support import symlink
from runledger.impact import analyze_impact, git_changed_paths, select_affected
from runledger.model import WorkflowError, load_workflow


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.manifest.write_text(json.dumps({"tasks": {
            "source": {"argv": ["never-run"], "inputs": ["data.csv"], "outputs": ["build/data"]},
            "left": {"argv": ["never-run"], "depends_on": ["source"], "inputs": ["build/data"]},
            "right": {"argv": ["never-run"], "depends_on": ["source"]},
            "finish": {"argv": ["never-run"], "depends_on": ["left", "right"]},
            "other": {"argv": ["never-run"], "inputs": ["other.txt"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(self.manifest)

    def test_follows_dependencies_and_limits_to_targets(self):
        result = analyze_impact(self.workflow, ["data.csv", "other.txt", "unused"], ["finish"])
        self.assertEqual([task["name"] for task in result["tasks"]], ["source", "left", "right", "finish"])
        self.assertEqual(result["tasks"][0]["inputs"], ["data.csv"])
        self.assertEqual(result["tasks"][-1]["dependencies"], ["left", "right"])
        self.assertEqual(result["unmatched"], ["other.txt", "unused"])
        self.assertFalse((self.root / ".runledger").exists())
        self.assertFalse((self.root / "build").exists())

    def test_changed_output_affects_producer_and_consumers(self):
        result = analyze_impact(self.workflow, ["build/data", "build/data"])
        self.assertEqual(result["paths"], ["build/data"])
        self.assertEqual(result["tasks"][0]["outputs"], ["build/data"])
        self.assertEqual(result["tasks"][1]["inputs"], ["build/data"])
        self.assertEqual(result["unmatched"], [])

    def test_workflow_changes_include_all_selected_tasks(self):
        result = analyze_impact(self.workflow, ["workflow.json", "unused"], ["left"])
        self.assertTrue(result["workflow_changed"])
        self.assertEqual([task["name"] for task in result["tasks"]], ["source", "left"])
        self.assertEqual(result["unmatched"], ["unused"])
        self.assertFalse((self.root / ".runledger").exists())
        cli = subprocess.run([sys.executable, "-m", "runledger", "impact", str(self.manifest), "workflow.json"],
                             check=True, capture_output=True, text=True)
        self.assertIn("flujo modificado", cli.stdout)

    def test_resolves_internal_aliases_and_rejects_unsafe_paths(self):
        (self.root / "data.csv").write_text("data", encoding="utf-8")
        symlink(self.root / "alias.csv", self.root / "data.csv")
        result = analyze_impact(self.workflow, ["alias.csv", "data.csv"])
        self.assertEqual(result["paths"], ["alias.csv"])
        self.assertEqual(result["tasks"][0]["inputs"], ["data.csv"])
        for path in ("../outside", ".runledger/lock", "/absolute"):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                analyze_impact(self.workflow, [path])
        with self.assertRaises(WorkflowError):
            analyze_impact(self.workflow, ["data.csv"], ["missing"])

    def test_glob_inputs_follow_changed_and_deleted_link_targets(self):
        (self.root / "data").mkdir()
        (self.root / "source.txt").write_text("one", encoding="utf-8")
        symlink(self.root / "data" / "alias.csv", self.root / "source.txt")
        symlink(self.root / "data" / "external.csv", self.root.parent / "outside")
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable], "input_globs": ["data/*.csv"],
                      "input_excludes": ["data/external.csv"]},
            "finish": {"argv": [sys.executable], "depends_on": ["build"]},
            "excluded": {"argv": [sys.executable], "input_globs": ["data/*.csv"],
                         "input_excludes": ["data/alias.csv", "data/external.csv"]},
        }}), encoding="utf-8")
        workflow = load_workflow(self.manifest)
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    (self.root / "source.txt").unlink()
                result = analyze_impact(workflow, ["source.txt"])
                self.assertEqual([task["name"] for task in result["tasks"]], ["build", "finish"])
                self.assertEqual(result["tasks"][0]["inputs"], ["source.txt"])
                self.assertEqual(result["unmatched"], [])

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_git_run_selects_glob_consumer_when_link_target_changes(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

        git("init", "-q")
        (self.root / "source.txt").write_text("one", encoding="utf-8")
        symlink(self.root / "alias.csv", self.root / "source.txt")
        (self.root / ".gitignore").write_text("result.txt\n.runledger/\n", encoding="utf-8")
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('result.txt').write_text(Path('alias.csv').read_text())"],
                      "input_globs": ["*.csv"], "outputs": ["result.txt"], "cache": True},
            "other": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]},
        }}), encoding="utf-8")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=" + str(self.root / "no-hooks"), "commit", "-qm", "initial")
        (self.root / "source.txt").write_text("two", encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest), "--git", "--json"],
                                check=True, capture_output=True, text=True)
        record = json.loads(result.stdout)
        self.assertEqual([task["name"] for task in record["tasks"]], ["build"])
        self.assertEqual((self.root / "result.txt").read_text(encoding="utf-8"), "two")

    def test_cli_json_and_human_output(self):
        command = [sys.executable, "-m", "runledger", "impact", str(self.manifest), "data.csv", "--target", "left"]
        result = subprocess.run(command + ["--json"], capture_output=True, text=True, check=True)
        self.assertEqual([task["name"] for task in json.loads(result.stdout)["tasks"]], ["source", "left"])
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("left: depende de source", result.stdout)
        invalid = subprocess.run(command[:5] + ["../outside"], capture_output=True, text=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertFalse((self.root / ".runledger").exists())

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_git_changes_include_renames_and_scope_to_project(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                                  capture_output=True, text=True).stdout

        git("init", "-q")
        project = self.root / "project"
        project.mkdir()
        for name in ("old name", "deleted", "modified"):
            (project / name).write_text(name, encoding="utf-8")
        git("add", "project")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=" + str(self.root / "no-hooks"), "commit", "-qm", "initial")
        git("mv", "project/old name", "project/new name")
        (project / "deleted").unlink()
        (project / "modified").write_text("changed", encoding="utf-8")
        (project / "new file").write_text("new", encoding="utf-8")
        (project / ".runledger").mkdir()
        (project / ".runledger" / "state").write_text("local", encoding="utf-8")
        (self.root / "outside").write_text("outside", encoding="utf-8")
        self.assertEqual(set(git_changed_paths(project)), {"old name", "new name", "deleted", "modified", "new file"})
        manifest = project / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": ["never-run"], "inputs": ["modified"]}}}),
                            encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "runledger", "impact", str(manifest), "--git", "--json"],
                                check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout)["tasks"][0]["inputs"], ["modified"])

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_git_outside_repository_reports_error(self):
        with self.assertRaises(WorkflowError):
            git_changed_paths(self.root)

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_unrelated_external_symlink_does_not_block_git_selection(self):
        project = self.root / "project"
        project.mkdir()
        link = project / "external"
        symlink(link, self.root / "outside-one")
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)
        git("init", "-q")
        git("add", "project/external")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=" + str(self.root / "no-hooks"), "commit", "-qm", "initial")
        link.unlink()
        link.symlink_to(self.root / "outside-two")
        (project / "source").write_text("changed", encoding="utf-8")
        manifest = project / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": ["never-run"], "inputs": ["source"]}}}),
                            encoding="utf-8")
        workflow = load_workflow(manifest)
        result = select_affected(workflow, None, None, git=True)["impact"]
        self.assertIn("external", result["unmatched"])
        self.assertEqual(result["tasks"][0]["inputs"], ["source"])
        with self.assertRaises(WorkflowError):
            analyze_impact(workflow, ["../outside-one"])
        with self.assertRaises(WorkflowError):
            analyze_impact(workflow, ["external"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "impact", str(manifest), "--git", "--json"],
                             check=True, capture_output=True, text=True)
        self.assertIn("external", json.loads(cli.stdout)["unmatched"])

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_git_base_includes_commits_and_working_tree(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                                  capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        def commit():
            git("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                "-c", "core.hooksPath=" + str(self.root / "no-hooks"), "commit", "-qm", "change")

        (self.root / "data.csv").write_text("one", encoding="utf-8")
        (self.root / "old").write_text("old", encoding="utf-8")
        nested = self.root / "nested"
        nested.mkdir()
        (nested / "file").write_text("one", encoding="utf-8")
        git("add", "data.csv", "old", "nested/file")
        commit()
        base = git("rev-parse", "HEAD")
        (self.root / "data.csv").write_text("two", encoding="utf-8")
        (nested / "file").write_text("two", encoding="utf-8")
        git("mv", "old", "new")
        git("add", "data.csv", "nested/file")
        commit()
        (self.root / "other.txt").write_text("local", encoding="utf-8")
        self.assertEqual(set(git_changed_paths(self.root, base)),
                         {"data.csv", "old", "new", "other.txt", "workflow.json", "nested/file"})
        self.assertEqual(git_changed_paths(nested, base), ["file"])
        result = subprocess.run([sys.executable, "-m", "runledger", "impact", str(self.manifest),
                                 "--base", base, "--json"], check=True, capture_output=True, text=True)
        self.assertTrue(json.loads(result.stdout)["workflow_changed"])
        for invalid in ("", "--help", "missing-ref", "a\0b"):
            with self.subTest(base=invalid), self.assertRaises(WorkflowError):
                git_changed_paths(self.root, invalid)


if __name__ == "__main__":
    unittest.main()
