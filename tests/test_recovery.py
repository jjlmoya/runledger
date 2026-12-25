import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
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


if __name__ == "__main__":
    unittest.main()
