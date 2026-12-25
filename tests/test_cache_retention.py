import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.cache_retention import prune_cache
from runledger.engine import run_workflow
from runledger.maintenance import prune_artifacts
from runledger.model import WorkflowError, load_workflow
from runledger.retention import prune_runs
from runledger.storage import run_lock


class CacheRetentionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.storage = self.root / ".runledger"
        self.source = self.root / "source"
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
            "inputs": ["source"], "outputs": ["out"], "cache": True,
        }}}), encoding="utf-8")
        self.workflow = load_workflow(manifest)

    def run_value(self, value):
        self.source.write_text(value, encoding="utf-8")
        return run_workflow(self.workflow)

    def test_preview_apply_and_reclaim_unreferenced_runs(self):
        first, second, third = [self.run_value(value) for value in ("one", "two", "three")]
        preview = prune_cache(self.root, keep=1)
        self.assertEqual(preview["retained"], [third["tasks"][0]["fingerprint"]])
        self.assertEqual(len(preview["removed"]), 2)
        self.assertEqual(len(list((self.storage / "cache").iterdir())), 3)
        applied = prune_cache(self.root, keep=1, apply=True)
        self.assertEqual(applied["removed"], preview["removed"])
        self.assertEqual(audit_state(self.root)["status"], "ok")
        removed = prune_runs(self.root, keep=1, apply=True)["removed"]
        self.assertEqual(set(removed), {first["id"], second["id"]})
        self.assertEqual(self.run_value("one")["tasks"][0]["status"], "succeeded")
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_existing_cached_run_keeps_its_origin_after_cache_removal(self):
        first = self.run_value("one")
        cached = self.run_value("one")
        self.assertEqual(cached["tasks"][0]["status"], "cached")
        prune_cache(self.root, keep=0, apply=True)
        result = prune_runs(self.root, keep=1, apply=True)
        self.assertEqual(set(result["retained"]), {first["id"], cached["id"]})
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_corruption_and_active_lock_prevent_deletion(self):
        self.run_value("one")
        cache = next((self.storage / "cache").iterdir())
        original = cache.read_bytes()
        cache.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "audit"):
            prune_cache(self.root, keep=0, apply=True)
        self.assertTrue(cache.exists())
        cache.write_bytes(original)
        with run_lock(self.storage), self.assertRaises(WorkflowError):
            prune_cache(self.root, keep=0, apply=True)
        self.assertTrue(cache.exists())

    def test_staging_failure_restores_all_entries(self):
        self.run_value("one")
        self.run_value("two")
        replace = os.replace
        calls = 0

        def fail_second(source, destination):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated failure")
            return replace(source, destination)

        with patch("runledger.cache_retention.os.replace", side_effect=fail_second), self.assertRaisesRegex(WorkflowError, "revirtieron"):
            prune_cache(self.root, keep=0, apply=True)
        self.assertEqual(len(list((self.storage / "cache").iterdir())), 2)
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_cli_and_invalid_limits(self):
        for value in (-1, True, 1.5):
            with self.assertRaises(WorkflowError):
                prune_cache(self.root, keep=value)
        self.assertEqual(prune_cache(self.root, keep=0)["removed"], [])
        self.assertFalse(self.storage.exists())
        self.run_value("one")
        result = subprocess.run([sys.executable, "-m", "runledger", "prune-cache", "--root", str(self.root),
                                 "--keep", "0", "--json"], capture_output=True, check=True, timeout=10)
        self.assertEqual(len(json.loads(result.stdout)["removed"]), 1)
        self.assertEqual(len(list((self.storage / "cache").iterdir())), 1)

    def test_interrupted_cleanup_blocks_further_pruning(self):
        self.run_value("one")
        staging = self.storage / "prune-cache-example"
        staging.mkdir()
        cache = next((self.storage / "cache").iterdir())
        cache.rename(staging / cache.name)
        self.assertIn("unfinished_prune", {issue["code"] for issue in audit_state(self.root)["issues"]})
        for operation in (lambda: prune_cache(self.root, keep=0, apply=True),
                          lambda: prune_runs(self.root, keep=1, apply=True)):
            with self.assertRaisesRegex(WorkflowError, "audit"):
                operation()
        with self.assertRaisesRegex(WorkflowError, "incompleta"):
            prune_artifacts(self.root, apply=True)
        (staging / cache.name).rename(cache)
        staging.rmdir()
        self.assertEqual(audit_state(self.root)["status"], "ok")


if __name__ == "__main__":
    unittest.main()
