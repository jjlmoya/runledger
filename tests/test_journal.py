import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from link_support import symlink
from runledger.audit import audit_state
from runledger.control import cancel_run
from runledger.engine import run_workflow
from runledger.events import run_journal
from runledger.maintenance import prune_artifacts
from runledger.model import WorkflowError, load_workflow


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "one": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"],
                    "outputs": ["out"], "cache": True},
            "two": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["one"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(manifest)

    def path(self, run_id):
        return self.root / ".runledger" / "runs" / run_id / "events.jsonl"

    def test_journal_matches_live_events_and_cli_replay(self):
        for jobs in (1, 2):
            events = []
            result = run_workflow(self.workflow, jobs=jobs, on_event=events.append)
            self.assertEqual(run_journal(result["id"], self.root), events)
            cli = subprocess.run([sys.executable, "-m", "runledger", "events", result["id"], "--root", str(self.root)],
                                 capture_output=True, check=True, timeout=10)
            self.assertEqual([json.loads(line) for line in cli.stdout.splitlines()], events)
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_interrupted_and_skipped_tasks_have_valid_journals(self):
        def cancel(event):
            if event["event"] == "task_started":
                cancel_run(event["run_id"], self.root)

        interrupted = run_workflow(self.workflow, on_event=cancel)
        self.assertEqual(run_journal(interrupted["id"], self.root)[-1]["status"], "interrupted")
        manifest = self.root / "failure.json"
        manifest.write_text(json.dumps({"tasks": {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(3)"]},
            "blocked": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
        }}))
        failed = run_workflow(load_workflow(manifest), keep_going=True)
        events = run_journal(failed["id"], self.root)
        self.assertTrue(any(e.get("task") == "blocked" and e.get("status") == "skipped" for e in events))
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_tampering_missing_and_truncated_journals_are_detected(self):
        record = run_workflow(self.workflow)
        path = self.path(record["id"])
        original = path.read_text(encoding="utf-8").splitlines()
        altered = [json.loads(line) for line in original]
        altered[2]["returncode"] = 42
        cases = ["\n".join(json.dumps(e) for e in altered) + "\n", "\n".join(original[:-1]) + "\n",
                 "\n".join([original[0], original[2], original[1], *original[3:]]) + "\n", "{\n"]
        for content in cases:
            with self.subTest(content=content[:40]):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(WorkflowError):
                    run_journal(record["id"], self.root)
                self.assertIn("invalid_event_log", {i["code"] for i in audit_state(self.root)["issues"]})
                with self.assertRaisesRegex(WorkflowError, "limpieza cancelada"):
                    prune_artifacts(self.root, apply=True)
        path.unlink()
        with self.assertRaises(WorkflowError):
            run_journal(record["id"], self.root)
        self.assertIn("invalid_event_log", {i["code"] for i in audit_state(self.root)["issues"]})

    def test_refuses_symlink_and_supports_legacy_records(self):
        record = run_workflow(self.workflow)
        path = self.path(record["id"])
        outside = self.root / "outside.jsonl"
        path.rename(outside)
        symlink(path, outside)
        with self.assertRaises(WorkflowError):
            run_journal(record["id"], self.root)
        self.assertIn("invalid_event_log", {i["code"] for i in audit_state(self.root)["issues"]})
        path.unlink()
        record.pop("events_file")
        record.pop("planned_tasks")
        record.pop("task_dependencies")
        (path.parent / "record.json").write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "no tiene"):
            run_journal(record["id"], self.root)
        self.assertEqual(audit_state(self.root)["status"], "ok")
