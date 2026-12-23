import json
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.fingerprint import digest_json, fingerprint_task, task_environment
from runledger.model import load_workflow


class FingerprintTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "source").write_text("one")
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "pass"], "inputs": ["source"], "outputs": ["out"]},
            "read": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }}))
        self.workflow = load_workflow(manifest)

    def test_digest_is_independent_of_mapping_order(self):
        self.assertEqual(digest_json({"a": 1, "b": 2}), digest_json({"b": 2, "a": 1}))

    def test_input_and_environment_change_the_key(self):
        task = self.workflow.tasks["build"]
        env = task_environment(task)
        first = fingerprint_task(self.workflow, task, {}, env)
        self.assertNotEqual(first, fingerprint_task(self.workflow, task, {}, {**env, "MODE": "other"}))
        (self.root / "source").write_text("two")
        self.assertNotEqual(first, fingerprint_task(self.workflow, task, {}, env))

    def test_dependency_outputs_change_the_key(self):
        task = self.workflow.tasks["read"]
        env = task_environment(task)
        previous = {"build": {"fingerprint": "abc", "outputs": {"out": "one"}}}
        first = fingerprint_task(self.workflow, task, previous, env)
        previous["build"]["outputs"]["out"] = "two"
        self.assertNotEqual(first, fingerprint_task(self.workflow, task, previous, env))

    def test_environment_is_explicit(self):
        task = self.workflow.tasks["build"]
        self.assertIn("PATH", task_environment(task))
        self.assertNotIn("HOME", task_environment(task))


if __name__ == "__main__":
    unittest.main()
