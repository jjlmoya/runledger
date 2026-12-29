import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.prune_recovery import recover_prune


class PruneRecoveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('ok')"],
            "outputs": ["out"], "cache": True,
        }}}), encoding="utf-8")
        self.run_id = run_workflow(load_workflow(manifest))["id"]
        self.storage = self.root / ".runledger"
        self.run = self.storage / "runs" / self.run_id
        self.cache = next((self.storage / "cache").glob("*.json"))
        self.run_stage = Path(tempfile.mkdtemp(prefix="prune-runs-", dir=self.storage))
        self.cache_stage = Path(tempfile.mkdtemp(prefix="prune-cache-", dir=self.storage))
        self.run.rename(self.run_stage / self.run.name)
        self.cache.rename(self.cache_stage / self.cache.name)

    def test_preview_and_restore_runs_and_cache(self):
        self.assertIn("unfinished_prune", {i["code"] for i in audit_state(self.root)["issues"]})
        preview = recover_prune(self.root)
        self.assertFalse(preview["applied"])
        self.assertEqual(len(preview["moves"]), 2)
        self.assertFalse(self.run.exists())
        cli = subprocess.run([sys.executable, "-m", "runledger", "recover-prune",
                              "--root", str(self.root), "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), preview)
        result = recover_prune(self.root, apply=True)
        self.assertEqual(result["audit"], "ok")
        self.assertTrue(self.run.is_dir())
        self.assertTrue(self.cache.is_file())
        self.assertFalse(self.run_stage.exists())
        self.assertFalse(self.cache_stage.exists())
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertEqual(recover_prune(self.root)["moves"], [])

    def test_collision_and_unknown_files_do_not_move_anything(self):
        shutil.copytree(self.run_stage / self.run.name, self.run)
        with self.assertRaisesRegex(WorkflowError, "destino"):
            recover_prune(self.root, apply=True)
        shutil.rmtree(self.run)
        (self.run_stage / self.run.name / "notes.txt").write_text("keep")
        with self.assertRaisesRegex(WorkflowError, "desconocidos"):
            recover_prune(self.root, apply=True)
        self.assertTrue((self.cache_stage / self.cache.name).exists())
        self.assertFalse(self.run.exists())

    def test_invalid_cache_origin_blocks_all_moves(self):
        path = self.cache_stage / self.cache.name
        data = json.loads(path.read_text())
        data["run_id"] = "f" * 32
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(WorkflowError, "Origen"):
            recover_prune(self.root, apply=True)
        self.assertFalse(self.run.exists())
        self.assertTrue(path.exists())

    def test_partial_cleanup_reports_remaining_audit_issues(self):
        unknown = self.storage / "runs" / ("f" * 32)
        unknown.mkdir()
        cli = subprocess.run([sys.executable, "-m", "runledger", "recover-prune",
                              "--root", str(self.root), "--apply", "--json"], capture_output=True)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["audit"], "issues")
        self.assertTrue(self.run.is_dir())
        self.assertTrue(self.cache.is_file())

    def test_invalid_cache_modes_are_rejected_before_moving(self):
        path = self.cache_stage / self.cache.name
        data = json.loads(path.read_text())
        data["modes"] = {"out": -1}
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(WorkflowError, "Permisos"):
            recover_prune(self.root, apply=True)
        self.assertFalse(self.run.exists())
        self.assertTrue(path.is_file())

    def test_corrupt_journal_is_rejected_before_moving(self):
        (self.run_stage / self.run.name / "events.jsonl").write_text("broken\n")
        with self.assertRaises(WorkflowError):
            recover_prune(self.root, apply=True)
        self.assertFalse(self.run.exists())
        self.assertTrue((self.cache_stage / self.cache.name).is_file())

    def test_move_failure_rolls_back(self):
        rename = os.rename
        count = 0

        def fail_second(src, dst):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("simulated")
            return rename(src, dst)

        with patch("runledger.prune_recovery.os.rename", side_effect=fail_second):
            with self.assertRaisesRegex(WorkflowError, "revirtieron"):
                recover_prune(self.root, apply=True)
        self.assertFalse(self.run.exists())
        self.assertTrue((self.run_stage / self.run.name).is_dir())
        self.assertTrue((self.cache_stage / self.cache.name).is_file())

    def test_empty_stages_are_removed_only_on_apply(self):
        recover_prune(self.root, apply=True)
        stage = Path(tempfile.mkdtemp(prefix="prune-cache-", dir=self.storage))
        self.assertEqual(recover_prune(self.root)["moves"], [])
        self.assertTrue(stage.is_dir())
        self.assertEqual(recover_prune(self.root, apply=True)["audit"], "ok")
        self.assertFalse(stage.exists())


if __name__ == "__main__":
    unittest.main()
