import json
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.bundle import bundle_timing, export_bundle
from runledger.engine import run_workflow
from runledger.locks import inspect_lock
from runledger.model import WorkflowError, load_workflow
from runledger.recovery import recover_run
from runledger.storage import history, show_run, write_json
from runledger.timeline import run_timeline
from runledger.timing import analyze_timing


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"], "outputs": ["out"]},
            "finish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }}))

    def abandon(self):
        script = ("import os,sys; from runledger.engine import run_workflow; from runledger.model import load_workflow; "
                  "run_workflow(load_workflow(sys.argv[1]), on_event=lambda e: os._exit(9) "
                  "if e['event']=='task_started' else None)")
        result = subprocess.run([sys.executable, "-c", script, str(self.manifest)], timeout=10)
        self.assertEqual(result.returncode, 9)
        run = history(self.root)[0]
        self.assertEqual(run["status"], "running")
        with self.assertRaises(WorkflowError):
            recover_run(run["id"], self.root)
        self.assertEqual(inspect_lock(self.root, apply=True)["status"], "removed")
        return run

    def test_recovers_real_abandoned_run_and_can_resume(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        before = (directory / "record.json").read_bytes(), (directory / "events.jsonl").read_bytes()
        self.assertEqual(recover_run(run["id"], self.root)["status"], "recoverable")
        self.assertEqual(before, ((directory / "record.json").read_bytes(), (directory / "events.jsonl").read_bytes()))
        cli = subprocess.run([sys.executable, "-m", "runledger", "recover", run["id"], "--root", str(self.root),
                              "--apply", "--json"], capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout)["status"], "recovered")
        record = show_run(run["id"], self.root)
        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["tasks"][0]["status"], "interrupted")
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertIsNone(analyze_timing(record)["wall_seconds"])
        archive = self.root / "recovered.zip"
        export_bundle(run["id"], archive, self.root)
        self.assertIsNone(bundle_timing(archive)["timing"]["wall_seconds"])
        with self.assertRaises(WorkflowError):
            run_timeline(run["id"], self.root)
        self.assertEqual(recover_run(run["id"], self.root, apply=True)["status"], "already_recovered")
        resumed = run_workflow(load_workflow(self.manifest), resume=run["id"])
        self.assertEqual(resumed["status"], "succeeded")

    def test_refuses_damaged_journal_and_rolls_back_write_failure(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        journal = directory / "events.jsonl"
        original = journal.read_bytes()
        journal.write_bytes(original + b"{broken")
        with self.assertRaises(WorkflowError):
            recover_run(run["id"], self.root, apply=True)
        self.assertEqual(show_run(run["id"], self.root)["status"], "running")
        journal.write_bytes(original)
        with patch("runledger.recovery._replace_bytes", side_effect=OSError("failure")):
            with self.assertRaises(OSError):
                recover_run(run["id"], self.root, apply=True)
        self.assertEqual(show_run(run["id"], self.root), run)
        self.assertEqual(journal.read_bytes(), original)

    def test_torn_final_line_requires_opt_in_and_preserves_original(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        journal = directory / "events.jsonl"
        torn = b'{"schema_version":1,"event":'
        original = journal.read_bytes() + torn
        journal.write_bytes(original)
        with self.assertRaises(WorkflowError):
            recover_run(run["id"], self.root, apply=True)
        preview = recover_run(run["id"], self.root, discard_torn_tail=True)
        self.assertEqual(preview["discarded_event_bytes"], len(torn))
        backup = directory / preview["original_journal"]
        self.assertFalse(backup.exists())
        self.assertEqual(journal.read_bytes(), original)
        cli = subprocess.run([sys.executable, "-m", "runledger", "recover", run["id"], "--root", str(self.root),
                              "--discard-torn-tail", "--apply", "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout)["status"], "recovered")
        self.assertEqual(backup.read_bytes(), original)
        recovered = show_run(run["id"], self.root)
        self.assertEqual(recovered["recovery_original_journal_sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertEqual(run_workflow(load_workflow(self.manifest), resume=run["id"])["status"], "succeeded")
        backup.write_bytes(b"modified")
        self.assertIn("corrupt_recovery_backup", {issue["code"] for issue in audit_state(self.root)["issues"]})
        backup.unlink()
        self.assertIn("missing_recovery_backup", {issue["code"] for issue in audit_state(self.root)["issues"]})
        recovered["recovery_original_journal_sha256"] = "invalid"
        write_json(directory / "record.json", recovered)
        self.assertIn("invalid_recovery_backup", {issue["code"] for issue in audit_state(self.root)["issues"]})

    def test_torn_tail_option_never_discards_complete_or_interior_lines(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        journal = directory / "events.jsonl"
        original = journal.read_bytes()
        for damaged in (original + b"{broken\n", original + b"{}",
                        b"{broken\n" + original + b"{partial"):
            with self.subTest(damaged=damaged):
                journal.write_bytes(damaged)
                with self.assertRaises(WorkflowError):
                    recover_run(run["id"], self.root, apply=True, discard_torn_tail=True)
                self.assertEqual(journal.read_bytes(), damaged)
                self.assertFalse((directory / "events.pre-recovery.jsonl").exists())

    def test_torn_tail_backup_collision_and_failed_commit_are_safe(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        journal = directory / "events.jsonl"
        original = journal.read_bytes() + b"{partial"
        journal.write_bytes(original)
        backup = directory / "events.pre-recovery.jsonl"
        backup.write_bytes(b"other")
        with self.assertRaisesRegex(WorkflowError, "copia"):
            recover_run(run["id"], self.root, apply=True, discard_torn_tail=True)
        self.assertEqual(show_run(run["id"], self.root), run)
        backup.unlink()
        with patch("runledger.recovery._replace_bytes", side_effect=OSError("failure")):
            with self.assertRaises(OSError):
                recover_run(run["id"], self.root, apply=True, discard_torn_tail=True)
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(journal.read_bytes(), original)
        self.assertEqual(show_run(run["id"], self.root), run)
        self.assertEqual(recover_run(run["id"], self.root, apply=True, discard_torn_tail=True)["status"], "recovered")

    def test_finishes_a_partially_staged_recovery(self):
        run = self.abandon()
        directory = self.root / ".runledger" / "runs" / run["id"]
        journal = directory / "events.jsonl"
        original = journal.read_bytes()
        recover_run(run["id"], self.root, apply=True)
        journal.write_bytes(original)
        self.assertEqual(recover_run(run["id"], self.root, apply=True)["status"], "recovered")
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_rejects_finished_runs(self):
        run = run_workflow(load_workflow(self.manifest))
        with self.assertRaises(WorkflowError):
            recover_run(run["id"], self.root, apply=True)

    def test_seals_a_completed_record_after_a_real_crash(self):
        script = ("import os,sys; import runledger.engine as engine; from runledger.model import load_workflow; "
                  "original=engine.append_event; "
                  "exec('def append(path,event):\\n if event[\\\"event\\\"] == \\\"run_finished\\\": os._exit(9)\\n original(path,event)'); "
                  "engine.append_event=append; engine.run_workflow(load_workflow(sys.argv[1]))")
        result = subprocess.run([sys.executable, "-c", script, str(self.manifest)], timeout=10)
        self.assertEqual(result.returncode, 9)
        run = history(self.root)[0]
        self.assertEqual(run["status"], "succeeded")
        inspect_lock(self.root, apply=True)
        self.assertEqual(recover_run(run["id"], self.root)["status"], "recoverable")
        recover_run(run["id"], self.root, apply=True)
        sealed = show_run(run["id"], self.root)
        self.assertEqual(sealed["status"], "succeeded")
        self.assertEqual(sealed["finished_at"], run["finished_at"])
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertEqual(recover_run(run["id"], self.root)["status"], "already_recovered")
        with self.assertRaises(WorkflowError):
            run_timeline(run["id"], self.root)

    def test_unsealed_record_with_inconsistent_tasks_is_rejected(self):
        run = self.abandon()
        path = self.root / ".runledger" / "runs" / run["id"] / "record.json"
        run.update(status="succeeded", finished_at=run["started_at"])
        run["tasks"][0].update(status="succeeded", elapsed_seconds=1, returncode=0)
        write_json(path, run)
        with self.assertRaises(WorkflowError):
            recover_run(run["id"], self.root, apply=True)
        self.assertEqual(show_run(run["id"], self.root), run)


if __name__ == "__main__":
    unittest.main()
