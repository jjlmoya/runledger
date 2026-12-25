import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.cache import inspect_entry
from runledger.artifacts import restore_outputs
from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.resume import matches


class ReuseSnapshotTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.input = self.root / "input.txt"
        self.input.write_text("original", encoding="utf-8")
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text(Path('input.txt').read_text())"],
                      "inputs": ["input.txt"], "outputs": ["out"], "cache": True},
            "finish": {"argv": [sys.executable, "-c", "from pathlib import Path; assert Path('allow').exists()"],
                       "depends_on": ["build"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(manifest)

    def mutate_input(self):
        self.input.write_text("changed", encoding="utf-8")

    def assert_rejected(self, result):
        self.assertEqual(result["status"], "failed")
        task = result["tasks"][0]
        self.assertEqual(task["status"], "failed")
        self.assertIn("inputs", task["snapshot_changes"])

    def test_cache_hit_rechecks_inputs_after_inspection(self):
        self.assertEqual(run_workflow(self.workflow, ["build"])["status"], "succeeded")

        def inspect_then_change(*args, **kwargs):
            decision = inspect_entry(*args, **kwargs)
            self.assertEqual(decision.reason, "hit")
            self.mutate_input()
            return decision

        with patch("runledger.execution.inspect_entry", side_effect=inspect_then_change):
            self.assert_rejected(run_workflow(self.workflow, ["build"]))
        self.assertEqual(run_workflow(self.workflow, ["build"])["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(encoding="utf-8"), "changed")

    def test_restoration_rechecks_inputs_after_copying(self):
        run_workflow(self.workflow, ["build"])
        (self.root / "out").unlink()

        def restore_then_change(*args, **kwargs):
            restored = restore_outputs(*args, **kwargs)
            self.assertTrue(restored)
            self.mutate_input()
            return restored

        with patch("runledger.execution.restore_outputs", side_effect=restore_then_change):
            self.assert_rejected(run_workflow(self.workflow, ["build"], restore=True))

    def test_resume_rechecks_inputs_after_matching(self):
        failed = run_workflow(self.workflow)
        self.assertEqual(failed["status"], "failed")
        (self.root / "allow").touch()

        def match_then_change(*args, **kwargs):
            matched = matches(*args, **kwargs)
            if matched:
                self.mutate_input()
            return matched

        with patch("runledger.execution.matches", side_effect=match_then_change):
            self.assert_rejected(run_workflow(self.workflow, resume=failed["id"]))
