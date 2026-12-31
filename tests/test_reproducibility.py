import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.reproducibility import check_reproducibility
from runledger.storage import write_json
from runledger.verify import verify_run


class ReproducibilityTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.tasks = {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"],
                      "inputs": ["source"], "outputs": ["out"], "pass_env": ["RUNLEDGER_TEST_SECRET"]},
            "report": {"argv": [sys.executable, "-c", "open('report','w').write('ok')"],
                       "depends_on": ["build"], "inputs": ["out"], "outputs": ["report"]},
        }
        (self.root / "source").write_text("input")
        self.write_manifest()
        env = patch.dict(os.environ, {"RUNLEDGER_TEST_SECRET": "secret-before"})
        env.start()
        self.addCleanup(env.stop)
        self.run = run_workflow(load_workflow(self.manifest))

    def write_manifest(self):
        self.manifest.write_text(json.dumps({"tasks": self.tasks}))

    def verify(self):
        return verify_run(self.run["id"], self.root, workflow_file=self.manifest)

    def test_matches_and_cli_does_not_execute(self):
        result = self.verify()
        self.assertEqual(result["status"], "verified")
        self.assertEqual([t["status"] for t in result["reproducibility"]["tasks"]], ["match", "match"])
        (self.root / "out").write_text("unchanged by verification")
        cli = subprocess.run([sys.executable, "-m", "runledger", "verify", self.run["id"], "--root", str(self.root),
                              "--workflow", str(self.manifest), "--json"], capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["status"], "changed")
        self.assertEqual((self.root / "out").read_text(), "unchanged by verification")

    def test_changed_command_invalidates_downstream_without_running_it(self):
        self.tasks["build"]["argv"][-1] = "raise Exception('must not execute')"
        self.write_manifest()
        result = self.verify()
        checks = result["reproducibility"]["tasks"]
        self.assertEqual(result["status"], "changed")
        self.assertIn("argv", checks[0]["fields"])
        self.assertEqual(checks[1]["reason"], "dependency_changed")
        self.assertEqual(checks[1]["dependencies"], ["build"])

    def test_environment_changes_do_not_disclose_values(self):
        with patch.dict(os.environ, {"RUNLEDGER_TEST_SECRET": "secret-after"}):
            result = self.verify()
        self.assertEqual(result["status"], "changed")
        self.assertIn("environment", result["reproducibility"]["tasks"][0]["fields"])
        self.assertNotIn("secret-after", json.dumps(result))
        self.assertNotIn("secret-before", json.dumps(result))
        with patch.dict(os.environ, {}, clear=True):
            result = self.verify()
            self.assertEqual(result["status"], "unverifiable")
            check = result["reproducibility"]["tasks"][0]
            self.assertEqual(check["reason"], "missing_environment")
            self.assertEqual(check["variables"], ["RUNLEDGER_TEST_SECRET"])
            downstream = result["reproducibility"]["tasks"][1]
            self.assertEqual(downstream["reason"], "dependency_unverifiable")
            self.assertEqual(downstream["dependencies"], ["build"])
            cli = subprocess.run([sys.executable, "-m", "runledger", "verify", self.run["id"],
                                  "--root", str(self.root), "--workflow", str(self.manifest)], capture_output=True)
            self.assertIn(b"Variables ausentes: RUNLEDGER_TEST_SECRET", cli.stdout)

    def test_plan_changes_and_legacy_records(self):
        self.tasks["extra"] = {"argv": [sys.executable, "-c", "pass"]}
        self.write_manifest()
        self.assertEqual(self.verify()["reproducibility"]["reason"], "plan_changed")
        del self.tasks["extra"]
        self.write_manifest()
        del self.run["planned_tasks"]
        write_json(self.root / ".runledger" / "runs" / self.run["id"] / "record.json", self.run)
        self.assertEqual(self.verify()["status"], "unverifiable")

    def test_targeted_run_ignores_unrelated_tasks(self):
        run = run_workflow(load_workflow(self.manifest), ["build"])
        self.tasks["extra"] = {"argv": [sys.executable, "-c", "pass"]}
        self.write_manifest()
        result = verify_run(run["id"], self.root, workflow_file=self.manifest)
        self.assertEqual(result["status"], "verified")
        self.assertEqual([task["name"] for task in result["reproducibility"]["tasks"]], ["build"])

    def test_missing_input_cannot_be_verified(self):
        (self.root / "source").unlink()
        result = self.verify()
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["reproducibility"]["tasks"][0]["status"], "unverifiable")
        self.assertEqual(result["reproducibility"]["tasks"][0]["paths"], ["source"])
        self.assertEqual(result["reproducibility"]["tasks"][0]["files"], [{"path": "source", "code": "input_missing"}])

    def test_missing_required_pattern_changes_fingerprint_and_dependents(self):
        (self.root / "receipt.csv").write_text("data", encoding="utf-8")
        self.tasks["build"].update(input_globs=["*.csv"], require_input_globs=True)
        self.write_manifest()
        self.run = run_workflow(load_workflow(self.manifest))
        (self.root / "receipt.csv").unlink()
        result = self.verify()["reproducibility"]
        self.assertEqual(result["status"], "changed")
        first, downstream = result["tasks"]
        self.assertEqual((first["status"], first["reason"], first["patterns"], first["paths"]),
                         ("changed", "required_input_globs_missing", ["*.csv"], ["receipt.csv"]))
        self.assertEqual((downstream["status"], downstream["reason"]), ("changed", "dependency_changed"))
        cli = subprocess.run([sys.executable, "-m", "runledger", "verify", self.run["id"],
                              "--root", str(self.root), "--workflow", str(self.manifest)], capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 1)
        self.assertIn(b"*.csv", cli.stdout)

    def test_new_required_pattern_is_reported_as_a_definition_change(self):
        self.tasks["build"].update(input_globs=["new/*.csv"], require_input_globs=True)
        self.write_manifest()
        check = self.verify()["reproducibility"]["tasks"][0]
        self.assertEqual(check["status"], "changed")
        self.assertEqual(check["fields"], ["input_globs", "require_input_globs"])
        self.assertEqual(check["patterns"], ["new/*.csv"])
        self.assertNotIn("paths", check)

    def test_input_directory_and_missing_working_directory_are_distinguished(self):
        (self.root / "source").unlink()
        (self.root / "source").mkdir()
        check = self.verify()["reproducibility"]["tasks"][0]
        self.assertEqual(check["files"], [{"path": "source", "code": "input_not_file"}])
        work = self.root / "work"
        work.mkdir()
        self.tasks = {"task": {"argv": [sys.executable, "-c", "pass"], "cwd": "work"}}
        self.write_manifest()
        flow = load_workflow(self.manifest)
        record = run_workflow(flow)
        work.rmdir()
        for expected in ("missing", "not_directory"):
            check = check_reproducibility(record, flow)["tasks"][0]
            self.assertEqual((check["reason"], check["directory_status"], check["directory"]),
                             ("working_directory_unavailable", expected, "work"))
            if expected == "missing":
                work.write_text("file", encoding="utf-8")

    def test_changed_input_paths_are_reported_without_environment_values(self):
        (self.root / "source").write_text("changed", encoding="utf-8")
        result = self.verify()["reproducibility"]
        self.assertEqual(result["tasks"][0]["paths"], ["source"])
        self.assertNotIn("paths", result["tasks"][1])
        self.assertNotIn("secret-before", json.dumps(result))

    def test_missing_executable_is_unverifiable_and_names_the_local_tool(self):
        with patch("runledger.fingerprint.resolve_executable", return_value=None):
            result = self.verify()["reproducibility"]
        self.assertEqual(result["status"], "unverifiable")
        self.assertEqual(result["tasks"][0]["reason"], "unavailable_executable")
        self.assertEqual(result["tasks"][1]["reason"], "dependency_unverifiable")
        self.assertNotIn(str(Path(sys.executable).parent), json.dumps(result["tasks"][0]))

    def test_missing_executable_does_not_hide_changed_commands(self):
        self.tasks["build"]["argv"][0] = "missing-compiler"
        self.write_manifest()
        with patch("runledger.fingerprint.resolve_executable", return_value=None):
            result = self.verify()["reproducibility"]
        check = result["tasks"][0]
        self.assertEqual(check["status"], "changed")
        self.assertIn("argv", check["fields"])
        self.assertTrue(check["executable_unavailable"])
        self.assertEqual(check["executable"], "missing-compiler")
        self.assertEqual(result["tasks"][1]["reason"], "dependency_changed")

    def test_rejects_workflow_from_another_root(self):
        other = self.root / "other"
        other.mkdir()
        manifest = other / "workflow.json"
        manifest.write_text(self.manifest.read_text())
        with self.assertRaises(WorkflowError):
            verify_run(self.run["id"], self.root, workflow_file=manifest)

    def test_identical_workflow_in_same_root_is_not_the_recorded_workflow(self):
        alternate = self.root / "alternate.json"
        alternate.write_bytes(self.manifest.read_bytes())
        result = verify_run(self.run["id"], self.root, workflow_file=alternate)
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["reproducibility"], {"status": "changed", "reason": "workflow_changed", "tasks": []})
        cli = subprocess.run([sys.executable, "-m", "runledger", "verify", self.run["id"], "--root", str(self.root),
                              "--workflow", str(alternate), "--json"], capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["reproducibility"]["reason"], "workflow_changed")
        self.assertEqual(self.verify()["status"], "verified")

    def test_missing_workflow_identity_is_unverifiable(self):
        del self.run["workflow"]
        result = check_reproducibility(self.run, load_workflow(self.manifest))
        self.assertEqual(result, {"status": "unverifiable", "reason": "missing_workflow", "tasks": []})


if __name__ == "__main__":
    unittest.main()
