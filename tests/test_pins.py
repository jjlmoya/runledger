import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.audit import audit_state
from runledger.engine import run_workflow
from runledger.maintenance import prune_artifacts
from runledger.model import WorkflowError, load_workflow
from runledger.pins import list_pins, set_pin
from runledger.retention import prune_runs


class PinTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "plain": {"argv": [sys.executable, "-c", "pass"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(manifest)
        self.index = self.root / ".runledger" / "pins.json"

    def run_task(self, name):
        return run_workflow(self.workflow, [name])["id"]

    def test_pins_preserve_old_runs_and_transitive_origins(self):
        origin = self.run_task("build")
        cached = self.run_task("build")
        result = set_pin(cached[:12], self.root, note="Performance baseline")
        self.assertTrue(result["changed"])
        self.assertFalse(set_pin(cached, self.root)["changed"])
        newest = self.run_task("plain")
        preview = prune_runs(self.root, keep=1)
        self.assertEqual(set(preview["retained"]), {origin, cached, newest})
        self.assertEqual(preview["removed"], [])
        self.assertEqual(list_pins(self.root)[cached]["note"], "Performance baseline")
        self.assertTrue(set_pin(cached, self.root, remove=True)["changed"])
        self.assertFalse(set_pin(cached, self.root, remove=True)["changed"])
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_unpin_allows_deletion_after_cache_is_released(self):
        old = self.run_task("plain")
        set_pin(old, self.root)
        self.run_task("plain")
        self.assertNotIn(old, prune_runs(self.root, keep=1, apply=True)["removed"])
        set_pin(old, self.root, remove=True)
        self.assertIn(old, prune_runs(self.root, keep=1, apply=True)["removed"])

    def test_invalid_or_dangling_pins_block_cleanup(self):
        old = self.run_task("plain")
        self.run_task("plain")
        for value, code in [("{", "invalid_pins"),
                            (json.dumps({"f" * 32: {"pinned_at": "2026-01-01T00:00:00+00:00", "note": ""}}),
                             "missing_pinned_run")]:
            self.index.write_text(value, encoding="utf-8")
            self.assertIn(code, {issue["code"] for issue in audit_state(self.root)["issues"]})
            with self.assertRaises(WorkflowError):
                prune_runs(self.root, keep=1, apply=True)
            with self.assertRaises(WorkflowError):
                prune_artifacts(self.root, apply=True)
            self.assertTrue((self.index.parent / "runs" / old).exists())

    @unittest.skipIf(os.name == "nt", "symlink creation may require privileges")
    def test_symlink_index_is_rejected(self):
        run = self.run_task("plain")
        outside = self.root / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        self.index.symlink_to(outside)
        with self.assertRaises(WorkflowError):
            set_pin(run, self.root)
        self.assertEqual(outside.read_text(), "{}")
        self.assertEqual(audit_state(self.root)["status"], "issues")

    def test_cli_and_invalid_arguments(self):
        self.assertEqual(list_pins(self.root), {})
        self.assertFalse(self.index.parent.exists())
        run = self.run_task("plain")

        def cli(*args):
            return subprocess.run([sys.executable, "-m", "runledger", *args, "--root", str(self.root), "--json"],
                                  capture_output=True, text=True, timeout=10)

        self.assertTrue(json.loads(cli("pin", run[:10], "--note", "Release").stdout)["pinned"])
        self.assertEqual(json.loads(cli("pins").stdout)[run]["note"], "Release")
        self.assertFalse(json.loads(cli("unpin", run).stdout)["pinned"])
        self.assertNotEqual(cli("pin", "bad").returncode, 0)
        self.assertNotEqual(cli("pin", run, "--note", "x" * 501).returncode, 0)
        self.assertEqual(json.loads(cli("pins").stdout), {})
