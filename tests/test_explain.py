import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.explain import explain_workflow
from runledger.model import WorkflowError, load_workflow


class ExplainTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.config = {"tasks": {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text(Path('input').read_text())"],
                      "inputs": ["input"], "outputs": ["out"], "pass_env": ["RUNLEDGER_TEST_SECRET"], "cache": True},
            "report": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('report').write_text(Path('out').read_text())"],
                       "depends_on": ["build"], "inputs": ["out"], "outputs": ["report"], "cache": True},
        }}
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        (self.root / "input").write_text("one", encoding="utf-8")
        self.workflow = load_workflow(self.manifest)
        self.environment = patch.dict(os.environ, {"RUNLEDGER_TEST_SECRET": "first-secret"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.baseline = run_workflow(self.workflow)["id"]

    def test_unchanged_and_changed_inputs_without_writes(self):
        unchanged = explain_workflow(self.workflow, self.baseline, ["report"])
        self.assertEqual([task["comparison"] for task in unchanged["tasks"]], ["same", "same"])
        self.assertEqual([task["preview"] for task in unchanged["tasks"]], ["cached", "cached"])
        (self.root / "input").write_text("two", encoding="utf-8")
        state = self.root / ".runledger"
        before = {p.relative_to(state): p.read_bytes() for p in state.rglob("*") if p.is_file()}
        result = explain_workflow(self.workflow, self.baseline, ["report"])
        self.assertEqual(result["tasks"][0]["comparison"], "different")
        self.assertEqual(result["tasks"][0]["paths"]["inputs"], ["input"])
        self.assertEqual(result["tasks"][1]["preview"], "deferred")
        self.assertEqual(result["tasks"][1]["comparison"], "unavailable")
        self.assertEqual(before, {p.relative_to(state): p.read_bytes() for p in state.rglob("*") if p.is_file()})
        self.assertEqual((self.root / "out").read_text(encoding="utf-8"), "one")

    def test_environment_values_and_arguments_are_not_disclosed(self):
        os.environ["RUNLEDGER_TEST_SECRET"] = "second-secret"
        self.config["tasks"]["build"]["argv"].append("private-argument")
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        cli = subprocess.run([sys.executable, "-m", "runledger", "explain", str(self.manifest),
                              "report", "--against", self.baseline, "--json"],
                             check=True, capture_output=True, text=True, timeout=10)
        result = json.loads(cli.stdout)
        self.assertIn("environment", result["tasks"][0]["fields"])
        self.assertIn("argv", result["tasks"][0]["fields"])
        for secret in ("first-secret", "second-secret", "private-argument"):
            self.assertNotIn(secret, cli.stdout)

    def test_new_task_and_missing_baseline(self):
        self.config["tasks"]["extra"] = {"argv": [sys.executable, "-c", "pass"]}
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        result = explain_workflow(load_workflow(self.manifest), self.baseline, ["extra"])
        self.assertEqual(result["tasks"][0]["comparison"], "no_baseline_task")
        with self.assertRaises(WorkflowError):
            explain_workflow(self.workflow, "0000")

    def test_missing_input_is_reported_as_unavailable(self):
        (self.root / "input").unlink()
        result = explain_workflow(self.workflow, self.baseline)
        self.assertEqual(result["tasks"][0]["preview"], "blocked")
        self.assertEqual(result["tasks"][0]["comparison"], "unavailable")
        self.assertEqual(result["tasks"][1]["preview"], "blocked")

    def test_restore_explains_downstream_using_verified_artifacts_without_writes(self):
        (self.root / "out").unlink()
        state = self.root / ".runledger"
        before = {p.relative_to(state): p.read_bytes() for p in state.rglob("*") if p.is_file()}
        ordinary = explain_workflow(self.workflow, self.baseline, ["report"])
        self.assertEqual([t["preview"] for t in ordinary["tasks"]], ["execute", "deferred"])
        result = explain_workflow(self.workflow, self.baseline, ["report"], restore=True)
        self.assertEqual([(t["preview"], t["comparison"]) for t in result["tasks"]],
                         [("restorable", "same"), ("cached", "same")])
        cli = subprocess.run([sys.executable, "-m", "runledger", "explain", str(self.manifest), "report",
                              "--against", self.baseline, "--restore", "--json"],
                             check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertNotIn("first-secret", cli.stdout)
        self.assertFalse((self.root / "out").exists())
        self.assertEqual(before, {p.relative_to(state): p.read_bytes() for p in state.rglob("*") if p.is_file()})

    def test_restore_does_not_predict_unknown_outputs_after_input_changes(self):
        (self.root / "out").unlink()
        (self.root / "input").write_text("changed", encoding="utf-8")
        result = explain_workflow(self.workflow, self.baseline, ["report"], restore=True)
        self.assertEqual([(t["preview"], t["comparison"]) for t in result["tasks"]],
                         [("execute", "different"), ("deferred", "unavailable")])
