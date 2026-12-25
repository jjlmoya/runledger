import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.doctor import inspect_prerequisites
from runledger.engine import run_workflow
from runledger.fingerprint import task_environment
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow


class PassEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "flow.json"
        script = "import os; from pathlib import Path; Path('out').write_text(os.environ['RUNLEDGER_TEST_TOKEN'])"
        self.task = {"argv": [sys.executable, "-c", script], "outputs": ["out"], "cache": True,
                     "pass_env": ["RUNLEDGER_TEST_TOKEN"]}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps({"tasks": {"build": self.task}}), encoding="utf-8")

    def test_inherited_value_affects_cache_without_appearing_in_record(self):
        workflow = load_workflow(self.manifest)
        with patch.dict(os.environ, {"RUNLEDGER_TEST_TOKEN": "private-first"}):
            first = run_workflow(workflow)
            self.assertEqual((self.root / "out").read_text(), "private-first")
            self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        with patch.dict(os.environ, {"RUNLEDGER_TEST_TOKEN": "private-second"}):
            second = run_workflow(workflow)
        self.assertEqual(second["tasks"][0]["status"], "succeeded")
        self.assertNotEqual(first["tasks"][0]["fingerprint"], second["tasks"][0]["fingerprint"])
        self.assertEqual((self.root / "out").read_text(), "private-second")
        for secret in ("private-first", "private-second"):
            self.assertNotIn(secret, json.dumps([first, second]))

    def test_missing_variable_blocks_preview_and_execution(self):
        workflow = load_workflow(self.manifest)
        with patch.dict(os.environ, {}, clear=True):
            doctor = inspect_prerequisites(workflow)
            self.assertIn({"task": "build", "code": "environment_missing", "variable": "RUNLEDGER_TEST_TOKEN"},
                          doctor["issues"])
            preview = preview_workflow(workflow)[0]
            self.assertEqual(preview["reason"], "missing_environment")
            self.assertEqual(preview["variables"], ["RUNLEDGER_TEST_TOKEN"])
            self.assertEqual(run_workflow(workflow)["status"], "failed")
        self.assertFalse((self.root / "out").exists())

    def test_invalid_names_and_explicit_overlap_are_rejected(self):
        for names, env in ((["BAD=NAME"], {}), (["Token", "TOKEN"], {}), (["TOKEN"], {"token": "x"})):
            with self.subTest(names=names):
                self.task.update(pass_env=names, env=env)
                self.save()
                with self.assertRaises(WorkflowError):
                    load_workflow(self.manifest)

    def test_only_named_variables_are_inherited(self):
        workflow = load_workflow(self.manifest)
        with patch.dict(os.environ, {"RUNLEDGER_TEST_TOKEN": "", "OTHER_SECRET": "hidden"}):
            env = task_environment(workflow.tasks["build"])
        self.assertEqual(env["RUNLEDGER_TEST_TOKEN"], "")
        self.assertNotIn("OTHER_SECRET", env)


if __name__ == "__main__":
    unittest.main()
