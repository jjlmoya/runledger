import json
import os
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest.mock import patch

from link_support import symlink
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.scaffold import initialize_project


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_inventory_template_matches_example_and_tracks_receipts(self):
        project = self.root / "inventory"
        cli = subprocess.run([sys.executable, "-m", "runledger", "init", str(project),
                              "--template", "inventory", "--language", "en", "--json"],
                             capture_output=True, encoding="utf-8", check=True, timeout=30)
        result = json.loads(cli.stdout)
        example = Path(__file__).resolve().parents[1] / "examples/inventory"
        for name in ("workflow.json", "inventory.py", "receipts/day-01.csv", "receipts/day-02.csv",
                     "receipts/drafts/unapproved.csv"):
            self.assertIn(name, result["files"])
            self.assertEqual((project / name).read_bytes(), (example / name).read_bytes())
        self.assertIn("runledger run workflow.json report", (project / "README.md").read_text(encoding="utf-8"))
        workflow = load_workflow(project / "workflow.json")

        def statuses():
            return [task["status"] for task in run_workflow(workflow, ["report"])["tasks"]]

        self.assertEqual(statuses(), ["succeeded", "succeeded"])
        self.assertEqual(statuses(), ["cached", "cached"])
        (project / "receipts/drafts/unapproved.csv").write_text("warehouse,sku,units\nNorth,NOTEBOOK,9999\n")
        self.assertEqual(statuses(), ["cached", "cached"])
        (project / "receipts/new.csv").write_text("warehouse,sku,units\nNorth,NOTEBOOK,5\n")
        self.assertEqual(statuses(), ["succeeded", "succeeded"])
        report = (project / "build/report.md").read_text(encoding="utf-8")
        self.assertIn("| North | NOTEBOOK | 14 |", report)
        self.assertNotIn("9999", report)

    def test_inventory_preserves_conflicts_and_rejects_linked_parents(self):
        receipts = self.root / "receipts"
        receipts.mkdir()
        existing = receipts / "day-01.csv"
        existing.write_text("existing", encoding="utf-8")
        with self.assertRaises(WorkflowError):
            initialize_project(self.root, template="inventory")
        self.assertEqual(existing.read_text(encoding="utf-8"), "existing")
        self.assertFalse((self.root / "workflow.json").exists())
        other = self.root / "other"
        other.mkdir()
        symlink(other / "receipts", receipts, target_is_directory=True)
        with self.assertRaises(WorkflowError):
            initialize_project(other, template="inventory")
        self.assertFalse((other / "workflow.json").exists())
        self.assertFalse((receipts / "day-02.csv").exists())

    def test_inventory_rolls_back_created_directories_on_write_failure(self):
        original_open = Path.open

        def failing_open(path, *args, **kwargs):
            if path.name == "unapproved.csv" and (args[0] if args else kwargs.get("mode")) == "x":
                raise OSError("write failed")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", failing_open), self.assertRaises(OSError):
            initialize_project(self.root, template="inventory")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_failure_recovery_template_matches_example_and_can_resume(self):
        project = self.root / "recovery"
        cli = subprocess.run([sys.executable, "-m", "runledger", "init", str(project),
                              "--template", "failure-recovery", "--language", "en"],
                             capture_output=True, encoding="utf-8", check=True)
        self.assertIn("runledger run workflow.json --language en", cli.stdout)
        example = Path(__file__).resolve().parents[1] / "examples/failure-recovery"
        for name in ("workflow.json", "process.py", "rules.json", "sales.csv"):
            self.assertEqual((project / name).read_text(encoding="utf-8"),
                             (example / name).read_text(encoding="utf-8"))
        workflow = load_workflow(project / "workflow.json")
        failed = run_workflow(workflow, keep_going=True)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual([task["status"] for task in failed["tasks"]], ["succeeded", "failed", "skipped"])
        (project / "rules.json").write_text('{"maximum_units": 20}\n', encoding="utf-8")
        resumed = run_workflow(workflow, resume=failed["id"])
        self.assertEqual(resumed["status"], "succeeded")
        self.assertEqual(resumed["tasks"][0]["status"], "resumed")
        self.assertTrue((project / "build/report.md").is_file())
        with self.assertRaisesRegex(WorkflowError, "Ya existen"):
            initialize_project(project, template="failure-recovery")
        self.assertIn("20", (project / "rules.json").read_text(encoding="utf-8"))

    def test_cli_creates_portable_project_and_cache_tracks_changes(self):
        project = self.root / "my project"
        cli = subprocess.run([sys.executable, "-m", "runledger", "init", str(project), "--json"],
                             capture_output=True, check=True, timeout=10)
        result = json.loads(cli.stdout)
        self.assertEqual(set(result["files"]), {"workflow.json", "tasks.py", "sales.csv", ".gitignore", "README.md"})
        self.assertEqual(result["preserved"], [])
        self.assertIn(".runledger/", (project / ".gitignore").read_text())
        readme = (project / "README.md").read_text(encoding="utf-8")
        for expected in ("runledger run workflow.json report", "build/report.md", "sales.csv", "runledger dashboard"):
            self.assertIn(expected, readme)
        environment = self.root / "venv"
        venv.EnvBuilder(with_pip=False).create(environment)
        binary = environment / ("Scripts" if os.name == "nt" else "bin")
        with patch.dict(os.environ, {"PATH": str(binary) + os.pathsep + os.environ.get("PATH", "")}):
            workflow = load_workflow(project / "workflow.json")
            first = run_workflow(workflow, ["report"])
            self.assertEqual(first["status"], "succeeded", first)
            self.assertEqual([task["status"] for task in first["tasks"]], ["succeeded", "succeeded"])
            second = run_workflow(workflow, ["report"])
            self.assertEqual([task["status"] for task in second["tasks"]], ["cached", "cached"])
            self.assertIn("**35**", (project / "build/report.md").read_text(encoding="utf-8"))
            (project / "sales.csv").write_text("product,units\nNotebook,2\n", encoding="utf-8")
            third = run_workflow(workflow, ["report"])
            self.assertEqual([task["status"] for task in third["tasks"]], ["succeeded", "succeeded"])
            self.assertIn("**2**", (project / "build/report.md").read_text(encoding="utf-8"))

    def test_preserves_existing_ignore_and_rejects_existing_starter(self):
        ignore = self.root / ".gitignore"
        ignore.write_text("existing\n")
        result = initialize_project(self.root)
        self.assertEqual(result["preserved"], [".gitignore"])
        self.assertEqual(ignore.read_text(), "existing\n")
        before = (self.root / "workflow.json").read_bytes()
        with self.assertRaisesRegex(WorkflowError, "Ya existen"):
            initialize_project(self.root)
        self.assertEqual((self.root / "workflow.json").read_bytes(), before)

    def test_starter_uses_running_python_without_a_python_command_on_path(self):
        project = self.root / "portable"
        cli = subprocess.run([sys.executable, "-m", "runledger", "init", str(project), "--language", "en"],
                             capture_output=True, encoding="utf-8", check=True)
        self.assertIn("Project created in", cli.stdout)
        manifest = json.loads((project / "workflow.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["$schema"], "https://raw.githubusercontent.com/jjlmoya/runledger/main/runledger/workflow.schema.json")
        self.assertEqual(manifest["tasks"]["summarize"]["argv"][0], "{python}")
        with patch.dict(os.environ, {"PATH": str(self.root / "no-tools")}):
            workflow = load_workflow(project / "workflow.json")
            self.assertEqual(workflow.tasks["summarize"].argv[0], sys.executable)
            self.assertEqual(run_workflow(workflow, ["report"])["status"], "succeeded")
        self.assertTrue((project / "build/report.md").is_file())

    def test_python_token_is_only_expanded_as_the_executable(self):
        path = self.root / "workflow.json"
        path.write_text(json.dumps({"tasks": {"test": {"argv": ["{python}", "-c", "pass", "{python}"]}}}),
                        encoding="utf-8")
        self.assertEqual(load_workflow(path).tasks["test"].argv, (sys.executable, "-c", "pass", "{python}"))

    def test_dangling_symlink_is_a_conflict(self):
        symlink(self.root / "tasks.py", self.root / "missing")
        with self.assertRaisesRegex(WorkflowError, "tasks.py"):
            initialize_project(self.root)
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertTrue((self.root / "tasks.py").is_symlink())

    def test_preserves_existing_readme_and_dangling_readme_link(self):
        readme = self.root / "README.md"
        readme.write_text("existing\n", encoding="utf-8")
        result = initialize_project(self.root)
        self.assertIn("README.md", result["preserved"])
        self.assertEqual(readme.read_text(encoding="utf-8"), "existing\n")
        other = self.root / "other"
        other.mkdir()
        symlink(other / "README.md", other / "missing")
        result = initialize_project(other)
        self.assertIn("README.md", result["preserved"])
        self.assertTrue((other / "README.md").is_symlink())

    def test_rolls_back_own_files_if_a_conflict_appears_during_creation(self):
        original_open = Path.open

        def racing_open(path, *args, **kwargs):
            if path.name == "tasks.py" and args[0] == "x":
                with original_open(path, "w", encoding="utf-8") as stream:
                    stream.write("another process")
                raise FileExistsError(path)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", racing_open), self.assertRaises(FileExistsError):
            initialize_project(self.root)
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertEqual((self.root / "tasks.py").read_text(), "another process")
