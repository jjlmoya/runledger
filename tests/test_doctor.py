import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.doctor import inspect_prerequisites
from runledger.model import WorkflowError, load_workflow


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "workflow.json"

    def workflow(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "doctor", str(self.manifest), *args],
                              capture_output=True, timeout=10)

    def test_generated_inputs_are_not_missing_and_nothing_runs(self):
        command = [sys.executable, "-c", "open('ran', 'w').close()"]
        workflow = self.workflow({
            "build": {"argv": command, "inputs": ["source"], "outputs": ["build/out"]},
            "report": {"argv": command, "depends_on": ["build"], "inputs": ["build/out"], "outputs": ["report"]},
            "unused": {"argv": ["missing-executable-runledger"]},
        })
        (self.root / "source").write_text("data")
        result = inspect_prerequisites(workflow, ["report"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual([task["name"] for task in result["tasks"]], ["build", "report"])
        self.assertEqual(result["tasks"][1]["inputs"], [{"path": "build/out", "status": "generated", "producer": "build"}])
        self.assertEqual(result["tasks"][0]["outputs"][0]["status"], "creatable")
        self.assertFalse((self.root / "ran").exists())
        self.assertFalse((self.root / ".runledger").exists())
        cli = self.cli("report", "--json")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)

    def test_reports_all_issues_without_exposing_environment(self):
        workflow = self.workflow({"bad": {"argv": ["missing-executable-runledger", "secret-argument"],
                                          "env": {"TOKEN": "secret-value"}, "inputs": ["missing", "folder"],
                                          "outputs": ["existing-dir"]}})
        (self.root / "folder").mkdir()
        (self.root / "existing-dir").mkdir()
        result = inspect_prerequisites(workflow)
        self.assertEqual(result["status"], "issues")
        self.assertEqual({issue["code"] for issue in result["issues"]},
                         {"executable_missing", "input_missing", "input_not_file", "output_not_file"})
        self.assertNotIn("secret", json.dumps(result))
        cli = self.cli("--json")
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertFalse((self.root / ".runledger").exists())

    def test_invalid_workflow_and_unknown_target_are_invocation_errors(self):
        self.workflow({"a": {"argv": [sys.executable, "-c", "pass"]}})
        self.assertEqual(self.cli("unknown", "--json").returncode, 2)
        with self.assertRaises(WorkflowError):
            inspect_prerequisites(load_workflow(self.manifest), ["unknown"])
        self.manifest.write_text("{}")
        self.assertEqual(self.cli().returncode, 2)


if __name__ == "__main__":
    unittest.main()
