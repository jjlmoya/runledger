import json
import os
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from link_support import symlink
from runledger.artifacts import ArtifactStore
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "read": {"argv": [sys.executable, "-c", "open('report', 'w').write(open('out').read())"],
                     "depends_on": ["build"], "inputs": ["out"], "outputs": ["report"], "cache": True},
            "independent": {"argv": [sys.executable, "-c", "pass"], "inputs": ["missing"]},
        }}))
        self.workflow = load_workflow(manifest)

    def test_preview_never_executes_or_creates_state(self):
        result = preview_workflow(self.workflow)
        self.assertEqual([task["status"] for task in result], ["execute", "deferred", "blocked"])
        self.assertFalse((self.root / ".runledger").exists())
        self.assertFalse((self.root / "out").exists())

    def test_cli_reports_blocked_inputs(self):
        result = subprocess.run(
            [sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"), "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)[-1]["status"], "blocked")

    def test_preview_lists_all_unavailable_inputs(self):
        (self.root / "directory").mkdir()
        manifest = self.root / "inputs.json"
        manifest.write_text(json.dumps({"tasks": {"check": {
            "argv": [sys.executable, "-c", "raise RuntimeError('must not execute')"],
            "inputs": ["absent", "directory", "also-absent"],
        }}}), encoding="utf-8")
        preview = preview_workflow(load_workflow(manifest))[0]
        self.assertEqual(preview["reason"], "unavailable_input")
        self.assertEqual(preview["issues"], [
            {"path": "absent", "code": "input_missing"},
            {"path": "directory", "code": "input_not_file"},
            {"path": "also-absent", "code": "input_missing"},
        ])
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(manifest)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(cli.returncode, 1)
        self.assertIn("input_not_file · directory", cli.stdout)
        self.assertIn("input_missing · also-absent", cli.stdout)
        self.assertFalse((self.root / ".runledger").exists())

    def test_missing_executable_is_blocked_without_creating_state(self):
        manifest = self.root / "missing.json"
        manifest.write_text(json.dumps({"tasks": {
            "missing": {"argv": [str(self.root / "missing-program")]}
        }}))
        result = preview_workflow(load_workflow(manifest))
        self.assertEqual(result[0]["status"], "blocked")
        self.assertEqual(result[0]["reason"], "unavailable_executable")
        self.assertFalse((self.root / ".runledger").exists())

    def test_blocked_dependencies_propagate_without_hiding_independent_work(self):
        manifest = self.root / "blocked.json"
        command = [sys.executable, "-c", "raise RuntimeError('must not execute')"]
        manifest.write_text(json.dumps({"tasks": {
            "missing": {"argv": command, "inputs": ["absent"]},
            "pending": {"argv": command},
            "join": {"argv": command, "depends_on": ["pending", "missing"]},
            "finish": {"argv": command, "depends_on": ["join"]},
        }}), encoding="utf-8")
        result = {task["name"]: task for task in preview_workflow(load_workflow(manifest))}
        self.assertEqual(result["missing"]["reason"], "unavailable_input")
        self.assertEqual(result["pending"]["status"], "execute")
        self.assertEqual(result["join"]["status"], "blocked")
        self.assertEqual(result["join"]["dependencies"], ["missing"])
        self.assertEqual(result["finish"]["reason"], "dependency_blocked")
        self.assertEqual(result["finish"]["dependencies"], ["join"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(manifest), "finish", "--json"],
                             capture_output=True, check=False)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)[-1]["status"], "blocked")
        self.assertFalse((self.root / ".runledger").exists())

    def test_preview_predicts_hits_and_defers_dirty_dependencies(self):
        run_workflow(self.workflow, ["read"])
        result = preview_workflow(self.workflow, ["read"])
        self.assertEqual([task["status"] for task in result], ["cached", "cached"])
        (self.root / "out").write_text("changed")
        result = preview_workflow(self.workflow, ["read"])
        self.assertEqual([task["status"] for task in result], ["execute", "deferred"])
        self.assertEqual(result[0]["reason"], "changed_outputs")

    def test_no_cache_preview_matches_forced_execution_without_writing(self):
        run_workflow(self.workflow, ["read"])
        state = self.root / ".runledger"
        before = {path.relative_to(state): path.read_bytes() for path in state.rglob("*") if path.is_file()}
        result = preview_workflow(self.workflow, ["read"], use_cache=False)
        self.assertEqual([(task["status"], task["reason"]) for task in result],
                         [("execute", "forced"), ("deferred", "dependency_will_run")])
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"),
                              "read", "--no-cache", "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), result)
        after = {path.relative_to(state): path.read_bytes() for path in state.rglob("*") if path.is_file()}
        self.assertEqual(before, after)
        run = run_workflow(self.workflow, ["read"], use_cache=False)
        self.assertEqual([task["status"] for task in run["tasks"]], ["succeeded", "succeeded"])
        self.assertEqual([task["cache"]["reason"] for task in run["tasks"]], ["forced", "forced"])

    def test_no_cache_rejects_restore_and_resume(self):
        for options in ({"restore": True}, {"resume": "unknown"}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                preview_workflow(self.workflow, use_cache=False, **options)
        for flag in (("--restore",), ("--resume", "unknown")):
            cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"),
                                  "--no-cache", "--affected", "unmatched", *flag], capture_output=True)
            self.assertEqual(cli.returncode, 2)

    def test_force_repeats_only_selected_tasks_and_preview_defers_dependents(self):
        run_workflow(self.workflow, ["read"])
        preview = preview_workflow(self.workflow, ["read"], force=["build"])
        self.assertEqual([(t["status"], t["reason"]) for t in preview],
                         [("execute", "forced"), ("deferred", "dependency_will_run")])
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"),
                              "read", "--force", "build", "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), preview)
        for jobs in (1, 2):
            run = run_workflow(self.workflow, ["read"], force=["build"], jobs=jobs)
            self.assertEqual([t["status"] for t in run["tasks"]], ["succeeded", "cached"])
            self.assertEqual(run["tasks"][0]["cache"]["reason"], "forced")
            self.assertEqual(run["options"]["force"], ["build"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.root / "flow.json"),
                              "read", "--force", "read", "--json"], capture_output=True, check=True)
        self.assertEqual([t["status"] for t in json.loads(cli.stdout)["tasks"]], ["cached", "succeeded"])

    def test_force_rejects_unselected_tasks_and_no_cache_without_writing(self):
        for command in ("run", "preview"):
            for flags in (("--force", "independent"), ("--force", "build", "--no-cache"),
                          ("--force", "build", "--affected", "unmatched")):
                with self.subTest(command=command, flags=flags):
                    cli = subprocess.run([sys.executable, "-m", "runledger", command, str(self.root / "flow.json"),
                                          "read", *flags, "--json"], capture_output=True)
                    self.assertEqual(cli.returncode, 2, cli.stdout + cli.stderr)
        self.assertFalse((self.root / ".runledger").exists())

    def test_force_overrides_resume_for_one_task(self):
        path = self.root / "resume.json"
        path.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"], "outputs": ["out"], "cache": True},
            "fail": {"argv": [sys.executable, "-c", "from pathlib import Path; assert Path('allow').exists()"],
                     "depends_on": ["build"]},
        }}), encoding="utf-8")
        workflow = load_workflow(path)
        failed = run_workflow(workflow)
        (self.root / "allow").touch()
        self.assertEqual(preview_workflow(workflow, resume=failed["id"], force=["build"])[0]["reason"], "forced")
        resumed = run_workflow(workflow, resume=failed["id"], force=["build"])
        self.assertEqual([task["status"] for task in resumed["tasks"]], ["succeeded", "succeeded"])
        self.assertEqual(resumed["tasks"][0]["cache"]["reason"], "forced")

    def test_restore_preview_checks_objects_without_writing(self):
        first = run_workflow(self.workflow, ["read"])
        (self.root / "out").unlink()
        result = preview_workflow(self.workflow, ["read"], restore=True)
        self.assertEqual([task["status"] for task in result], ["restorable", "cached"])
        self.assertEqual(result[1]["reason"], "hit")
        self.assertFalse((self.root / "out").exists())
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"),
                              "read", "--restore", "--json"], capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)[0]["status"], "restorable")
        restored = run_workflow(self.workflow, ["read"], restore=True)
        self.assertEqual([task["status"] for task in restored["tasks"]], ["restored", "cached"])
        self.assertEqual(restored["tasks"][0]["cached_from"], first["id"])

    def test_restore_preview_simulates_nested_glob_inputs_and_modes(self):
        manifest = self.root / "glob.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c",
                "from pathlib import Path; p=Path('generated/a.txt'); p.parent.mkdir(exist_ok=True); p.write_text('ok')"],
                "outputs": ["generated/a.txt"], "cache": True},
            "read": {"argv": [sys.executable, "-c", "open('report','w').write('done')"],
                "depends_on": ["build"], "input_globs": ["generated/*.txt"],
                "outputs": ["report"], "cache": True},
            "finish": {"argv": [sys.executable, "-c", "open('final','w').write('done')"],
                "depends_on": ["read"], "inputs": ["report"], "outputs": ["final"], "cache": True},
        }}), encoding="utf-8")
        workflow = load_workflow(manifest)
        run_workflow(workflow)
        (self.root / "generated/a.txt").unlink()
        (self.root / "generated").rmdir()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([task["status"] for task in preview], ["restorable", "cached", "cached"])
        self.assertFalse((self.root / "generated").exists())
        actual = run_workflow(workflow, restore=True)
        self.assertEqual([task["status"] for task in actual["tasks"]], ["restored", "cached", "cached"])
        self.assertEqual([task["fingerprint"] for task in preview], [task["fingerprint"] for task in actual["tasks"]])

        (self.root / "generated/a.txt").write_text("changed", encoding="utf-8")
        (self.root / "generated/extra.txt").write_text("new", encoding="utf-8")
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([task["status"] for task in preview], ["restorable", "execute", "deferred"])
        self.assertEqual((self.root / "generated/a.txt").read_text(), "changed")

    def test_restore_preview_still_blocks_unrelated_missing_executable(self):
        manifest = self.root / "missing-tool.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "missing": {"argv": [str(self.root / "missing-program")], "depends_on": ["build"]},
        }}), encoding="utf-8")
        workflow = load_workflow(manifest)
        run_workflow(workflow, ["build"])
        (self.root / "out").unlink()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([(t["status"], t["reason"]) for t in preview],
                         [("restorable", "restored"), ("blocked", "unavailable_executable")])

    def test_restore_preview_includes_glob_alias_to_missing_output(self):
        (self.root / "links").mkdir()
        symlink(self.root / "links/alias.txt", self.root / "out")
        manifest = self.root / "alias.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "read": {"argv": [sys.executable, "-c", "open('report','w').write('done')"],
                     "depends_on": ["build"], "input_globs": ["links/*.txt"],
                     "outputs": ["report"], "cache": True},
        }}), encoding="utf-8")
        workflow = load_workflow(manifest)
        run_workflow(workflow)
        (self.root / "out").unlink()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([task["status"] for task in preview], ["restorable", "cached"])
        self.assertFalse((self.root / "out").exists())
        actual = run_workflow(workflow, restore=True)
        self.assertEqual([task["fingerprint"] for task in preview], [task["fingerprint"] for task in actual["tasks"]])

    def test_restore_preview_defers_working_directory_created_by_dependency(self):
        manifest = self.root / "cwd.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c",
                "from pathlib import Path; Path('generated').mkdir(); Path('generated/out').touch()"],
                "outputs": ["generated/out"], "cache": True},
            "read": {"argv": [sys.executable, "-c", "open('report','w').write('ok')"],
                     "depends_on": ["build"], "cwd": "generated", "outputs": ["generated/report"], "cache": True},
        }}), encoding="utf-8")
        workflow = load_workflow(manifest)
        run_workflow(workflow)
        (self.root / "generated/out").unlink()
        (self.root / "generated/report").unlink()
        (self.root / "generated").rmdir()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([(t["status"], t["reason"]) for t in preview],
                         [("restorable", "restored"), ("deferred", "dependency_pending")])
        self.assertFalse((self.root / "generated").exists())
        actual = run_workflow(workflow, restore=True)
        self.assertEqual([t["status"] for t in actual["tasks"]], ["restored", "restored"])

    @unittest.skipIf(os.name == "nt", "POSIX executable script")
    def test_restore_preview_defers_generated_executable_lookup(self):
        script = "#!" + sys.executable + "\nprint('ok')\n"
        manifest = self.root / "tool.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c",
                f"from pathlib import Path; p=Path('tool'); p.write_text({script!r}); p.chmod(0o755)"],
                "outputs": ["tool"], "cache": True},
            "use": {"argv": ["./tool"], "depends_on": ["build"], "inputs": ["tool"]},
        }}), encoding="utf-8")
        workflow = load_workflow(manifest)
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")
        (self.root / "tool").unlink()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([t["status"] for t in preview], ["restorable", "deferred"])
        self.assertFalse((self.root / "tool").exists())
        self.assertEqual(run_workflow(workflow, restore=True)["status"], "succeeded")

    def test_restore_preview_falls_back_when_object_is_corrupt(self):
        first = run_workflow(self.workflow, ["build"])
        digest = first["tasks"][0]["outputs"]["out"]
        store = ArtifactStore(self.root / ".runledger")
        store._path(digest).write_text("corrupt")
        (self.root / "out").unlink()
        result = preview_workflow(self.workflow, ["build"], restore=True)[0]
        self.assertEqual((result["status"], result["reason"]), ("execute", "artifact_unavailable"))
        self.assertEqual(store._path(digest).read_text(), "corrupt")
        self.assertFalse((self.root / "out").exists())

    def test_restore_preview_rejects_symlink_destination(self):
        run_workflow(self.workflow, ["build"])
        (self.root / "out").unlink()
        protected = self.root / "protected"
        protected.write_text("changed")
        symlink(self.root / "out", protected)
        result = preview_workflow(self.workflow, ["build"], restore=True)[0]
        self.assertEqual((result["status"], result["reason"]), ("blocked", "unavailable_restore"))
        self.assertEqual(protected.read_text(), "changed")
        self.assertEqual(run_workflow(self.workflow, ["build"], restore=True)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
