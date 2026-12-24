import errno
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.cli import _event
from runledger.control import cancel_run
from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.storage import show_run


class EventTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def workflow(self, tasks):
        path = self.root / "workflow.json"
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(path)

    def test_serial_and_parallel_events_follow_persisted_state(self):
        workflow = self.workflow({
            "one": {"argv": [sys.executable, "-c", "pass", "private-argument"]},
            "two": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["one"]},
            "other": {"argv": [sys.executable, "-c", "pass"]},
        })
        for jobs in (1, 3):
            events = []

            def receive(event):
                events.append(event)
                record = show_run(event["run_id"], self.root)
                if event["event"] == "run_finished":
                    self.assertEqual(record["status"], event["status"])
                    self.assertIsNotNone(record["finished_at"])
                if event["event"] == "task_finished":
                    task = next(t for t in record["tasks"] if t["name"] == event["task"])
                    self.assertEqual(task["status"], event["status"])

            result = run_workflow(workflow, jobs=jobs, on_event=receive)
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(events[0]["event"], "run_started")
            self.assertEqual(events[-1]["event"], "run_finished")
            self.assertEqual({e["run_id"] for e in events}, {result["id"]})
            self.assertTrue(all(e["schema_version"] == 1 for e in events))
            self.assertNotIn("private-argument", json.dumps(events))
            for name in ("one", "two", "other"):
                kinds = [e["event"] for e in events if e.get("task") == name]
                self.assertEqual(kinds, ["task_started", "task_finished"])

    def test_skipped_and_cancelled_tasks_are_reported(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
            "blocked": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
        })
        events = []
        result = run_workflow(workflow, keep_going=True, on_event=events.append)
        self.assertEqual(result["status"], "failed")
        self.assertEqual([(e["event"], e.get("status")) for e in events if e.get("task") == "blocked"],
                         [("task_finished", "skipped")])
        events.clear()

        def cancel_on_start(event):
            events.append(event)
            if event["event"] == "task_started":
                cancel_run(event["run_id"], self.root)

        result = run_workflow(workflow, on_event=cancel_on_start)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(events[-1]["status"], "interrupted")
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_sink_error_leaves_a_closed_record_and_releases_lock(self):
        workflow = self.workflow({"task": {"argv": [sys.executable, "-c", "pass"]}})
        run_id = None

        def broken(event):
            nonlocal run_id
            run_id = event["run_id"]
            if event["event"] == "task_started":
                raise BrokenPipeError("consumer closed")

        with self.assertRaises(BrokenPipeError):
            run_workflow(workflow, jobs=2, on_event=broken)
        self.assertEqual(show_run(run_id, self.root)["status"], "interrupted")
        self.assertFalse((self.root / ".runledger/lock").exists())
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_cli_streams_before_task_completion(self):
        script = ("import time; from pathlib import Path; deadline=time.monotonic()+15; "
                  "exec(\"while not Path('release').exists() and time.monotonic()<deadline:\\n time.sleep(.02)\")")
        self.workflow({"slow": {"argv": [sys.executable, "-c", script]}})
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(self.root / "workflow.json"), "--events"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    first = json.loads(pool.submit(process.stdout.readline).result(timeout=6))
                    second = json.loads(pool.submit(process.stdout.readline).result(timeout=6))
                finally:
                    (self.root / "release").touch()
            self.assertEqual([first["event"], second["event"]], ["run_started", "task_started"])
            output, errors = process.communicate(timeout=6)
            self.assertEqual(process.returncode, 0, errors)
            rest = [json.loads(line) for line in output.splitlines()]
            self.assertEqual([e["event"] for e in rest], ["task_finished", "run_finished"])
        finally:
            (self.root / "release").touch()
            if process.poll() is None:
                process.kill()
                process.wait()

    def test_no_affected_tasks_emits_one_event_without_state(self):
        self.workflow({"task": {"argv": [sys.executable, "-c", "pass"]}})
        result = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.root / "workflow.json"),
                                 "--affected", "unrelated", "--events"], capture_output=True, check=True, timeout=10)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "run_skipped")
        self.assertIsNone(events[0]["run_id"])
        self.assertFalse((self.root / ".runledger").exists())

    def test_closed_event_pipe_does_not_leave_an_active_run(self):
        script = ("import time; from pathlib import Path; deadline=time.monotonic()+15; "
                  "exec(\"while not Path('release').exists() and time.monotonic()<deadline:\\n time.sleep(.02)\")")
        self.workflow({"slow": {"argv": [sys.executable, "-c", script]}})
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(self.root / "workflow.json"), "--events"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    pool.submit(process.stdout.readline).result(timeout=6)
                    pool.submit(process.stdout.readline).result(timeout=6)
                finally:
                    process.stdout.close()
                    (self.root / "release").touch()
            code = process.wait(timeout=6)
            errors = process.stderr.read()
            self.assertEqual(code, 1, errors)
            self.assertEqual(errors, b"")
            self.assertFalse((self.root / ".runledger/lock").exists())
            self.assertEqual(audit_state(self.root)["status"], "ok")
        finally:
            (self.root / "release").touch()
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stderr.close()

    def test_windows_invalid_argument_on_closed_event_pipe_is_normalized(self):
        with patch("runledger.cli.os.name", "nt"), \
             patch("runledger.cli.write_bytes", side_effect=OSError(errno.EINVAL, "invalid argument")):
            with self.assertRaises(BrokenPipeError):
                _event({"event": "test"})
