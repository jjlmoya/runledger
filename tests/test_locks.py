import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.control import process_state
from runledger.locks import inspect_lock
from runledger.model import WorkflowError
from runledger.storage import host_fingerprint, run_lock, storage_path
from link_support import symlink


class LockRecoveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.storage = storage_path(self.root)
        self.lock = self.storage / "lock"

    def test_absent_and_active_locks_are_never_removed(self):
        self.assertEqual(inspect_lock(self.root)["status"], "absent")
        self.assertEqual(inspect_lock(self.root, apply=True)["status"], "absent")
        self.assertFalse(self.storage.exists())
        self.assertEqual(process_state(os.getpid()), "alive")
        with run_lock(self.storage, run_id="a" * 32):
            self.assertEqual(inspect_lock(self.root)["status"], "active")
            with self.assertRaises(WorkflowError):
                inspect_lock(self.root, apply=True)
            self.assertTrue(self.lock.is_file())

    def test_recovers_a_real_abandoned_lock(self):
        script = ("import os,sys; from pathlib import Path; from runledger.storage import run_lock,storage_path; "
                  "lock=run_lock(storage_path(Path(sys.argv[1])),run_id='a'*32); lock.__enter__(); os._exit(7)")
        result = subprocess.run([sys.executable, "-c", script, str(self.root)], timeout=10)
        self.assertEqual(result.returncode, 7)
        preview = inspect_lock(self.root)
        self.assertEqual(preview["status"], "stale")
        self.assertTrue(self.lock.exists())
        cli = subprocess.run([sys.executable, "-m", "runledger", "unlock", "--root", str(self.root),
                              "--apply", "--json"], capture_output=True, timeout=10, check=True)
        self.assertEqual(json.loads(cli.stdout)["status"], "removed")
        self.assertFalse(self.lock.exists())
        with run_lock(self.storage):
            self.assertEqual(inspect_lock(self.root)["status"], "active")

    def test_unknown_legacy_foreign_and_unreadable_locks_are_preserved(self):
        self.storage.mkdir()
        for contents, reason in (("123\n\n" + "a" * 32 + "\n", "legacy_lock"),
                                 ("123\n\n" + "a" * 32 + "\n" + "0" * 64 + "\n", "different_host"),
                                 ("broken", "invalid_lock")):
            self.lock.write_text(contents)
            self.assertEqual(inspect_lock(self.root)["reason"], reason)
            with self.assertRaises(WorkflowError):
                inspect_lock(self.root, apply=True)
            self.assertEqual(self.lock.read_text(), contents)
        self.lock.unlink()
        target = self.root / "target"
        target.write_text("untouched")
        symlink(self.lock, target)
        self.assertEqual(inspect_lock(self.root)["status"], "unknown")
        with self.assertRaises(WorkflowError):
            inspect_lock(self.root, apply=True)
        self.assertEqual(target.read_text(), "untouched")

    def test_rechecks_process_and_lock_before_removal(self):
        self.storage.mkdir()
        self.lock.write_text("123\n\n" + "a" * 32 + "\n" + host_fingerprint() + "\n")
        with patch("runledger.locks.process_state", side_effect=["dead", "alive"]):
            with self.assertRaisesRegex(WorkflowError, "cambió"):
                inspect_lock(self.root, apply=True)
        self.assertTrue(self.lock.exists())
        self.assertFalse((self.storage / "unlock.lock").exists())
        with patch("runledger.locks.process_state", return_value="unknown"):
            self.assertEqual(inspect_lock(self.root)["reason"], "process_unknown")
        (self.storage / "unlock.lock").touch()
        with self.assertRaisesRegex(WorkflowError, "recuperación"):
            inspect_lock(self.root, apply=True)
        self.assertTrue(self.lock.exists())

    def test_interrupted_unlock_guard_reports_its_owner_without_removing_it(self):
        self.storage.mkdir()
        script = ("import os,sys; from pathlib import Path; import runledger.locks as locks; "
                  "locks._inspect=lambda path: os._exit(7); locks.inspect_lock(Path(sys.argv[1]), apply=True)")
        result = subprocess.run([sys.executable, "-c", script, str(self.root)], timeout=10)
        self.assertEqual(result.returncode, 7)
        guard = self.storage / "unlock.lock"
        self.assertTrue(guard.is_file())
        preview = inspect_lock(self.root)
        self.assertEqual(preview["status"], "absent")
        self.assertEqual(preview["unlock_guard"]["status"], "stale")
        self.assertGreater(preview["unlock_guard"]["pid"], 0)
        cli = subprocess.run([sys.executable, "-m", "runledger", "unlock", "--root", str(self.root), "--json"],
                             capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout), preview)
        with self.assertRaisesRegex(WorkflowError, "stale, PID"):
            inspect_lock(self.root, apply=True)
        self.assertTrue(guard.exists())
        guard.write_bytes(b"")
        self.assertEqual(inspect_lock(self.root)["unlock_guard"]["reason"], "invalid_lock")


if __name__ == "__main__":
    unittest.main()
