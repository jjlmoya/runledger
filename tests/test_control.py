import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.control import Cancellation, RunCancelled, _process_alive, cancel_run
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.storage import history, show_run


class CancellationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def manifest(self, tasks):
        path = self.root / "workflow.json"
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return path

    def wait_for(self, marker, process):
        deadline = time.monotonic() + 8
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists())

    def test_observed_cancellation_remains_set_after_request_removal(self):
        request = self.root / "cancel.request"
        cancellation = Cancellation(request)
        self.assertFalse(cancellation.is_set())
        request.touch()
        self.assertTrue(cancellation.is_set())
        request.unlink()
        self.assertTrue(cancellation.is_set())
        self.assertTrue(cancellation.wait(0))

    def test_interrupted_worker_stops_parallel_scheduling(self):
        path = self.manifest({
            "first": {"argv": [sys.executable, "-c", "pass"]},
            "after": {"argv": [sys.executable, "-c", "open('bad', 'w').close()"],
                      "depends_on": ["first"]},
        })
        with patch("runledger.execution.run_process", side_effect=RunCancelled()) as process:
            record = run_workflow(load_workflow(path), jobs=2, keep_going=True)
        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["interruption"], "cancel_requested")
        self.assertEqual([task["name"] for task in record["tasks"]], ["first"])
        self.assertEqual(process.call_count, 1)
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_cancel_and_resume_serial_and_parallel(self):
        slow = ("import time; from pathlib import Path; Path('started').touch(); "
                "deadline=time.monotonic()+15; "
                "exec(\"while not Path('allow').exists() and time.monotonic()<deadline:\\n time.sleep(.02)\"); "
                "Path('slow').write_text('ok')")
        for jobs in (1, 3):
            with self.subTest(jobs=jobs):
                for name in ("started", "allow", "done", "slow", "after"):
                    (self.root / name).unlink(missing_ok=True)
                path = self.manifest({
                    "done": {"argv": [sys.executable, "-c", "open('done','w').write('ok')"], "outputs": ["done"]},
                    "slow": {"argv": [sys.executable, "-c", slow], "depends_on": ["done"], "outputs": ["slow"]},
                    "after": {"argv": [sys.executable, "-c", "open('after','w').close()"], "depends_on": ["slow"]},
                })
                process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(path), "--jobs", str(jobs), "--json"],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    self.wait_for(self.root / "started", process)
                    run_id = history(self.root)[0]["id"]
                    result = subprocess.run([sys.executable, "-m", "runledger", "cancel", run_id,
                                             "--root", str(self.root), "--json"], capture_output=True, timeout=5, check=True)
                    self.assertEqual(json.loads(result.stdout)["status"], "requested")
                    output, errors = process.communicate(timeout=6)
                    self.assertEqual(process.returncode, 130, errors)
                    record = json.loads(output)
                    self.assertEqual(record["status"], "interrupted")
                    self.assertEqual(record["interruption"], "cancel_requested")
                    self.assertEqual({t["name"]: t["status"] for t in record["tasks"]},
                                     {"done": "succeeded", "slow": "interrupted"})
                    self.assertFalse((self.root / "after").exists())
                    self.assertEqual(audit_state(self.root)["status"], "ok")
                    with self.assertRaisesRegex(WorkflowError, "terminó"):
                        cancel_run(run_id, self.root)
                    (self.root / "allow").touch()
                    resumed = run_workflow(load_workflow(path), resume=run_id, jobs=jobs)
                    self.assertEqual(resumed["status"], "succeeded")
                    self.assertEqual(resumed["tasks"][0]["status"], "resumed")
                finally:
                    (self.root / "allow").touch()
                    try:
                        process.communicate(timeout=6)
                    finally:
                        if process.poll() is None:
                            process.kill()
                            process.wait()

    def test_cancel_during_retry_delay(self):
        path = self.manifest({"retry": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('attempt').touch(); raise SystemExit(1)"],
                                        "retries": 2, "retry_delay": 60}})
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(path), "--json"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.wait_for(self.root / "attempt", process)
            time.sleep(0.2)
            run_id = history(self.root)[0]["id"]
            cancel_run(run_id, self.root)
            output, errors = process.communicate(timeout=6)
            self.assertEqual(process.returncode, 130, errors)
            record = json.loads(output)
            self.assertEqual(record["status"], "interrupted")
            self.assertEqual(len(record["tasks"][0]["attempts"]), 1)
            self.assertEqual(show_run(run_id, self.root)["status"], "interrupted")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    def test_cancel_stops_all_parallel_tasks(self):
        tasks = {}
        for name in ("one", "two"):
            script = (f"import time; from pathlib import Path; Path('{name}').touch(); "
                      "time.sleep(15)")
            tasks[name] = {"argv": [sys.executable, "-c", script], "retries": 1}
        tasks["after"] = {"argv": [sys.executable, "-c", "open('after','w').close()"],
                          "depends_on": ["one", "two"]}
        path = self.manifest(tasks)
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(path), "--jobs", "2", "--json"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for name in ("one", "two"):
                self.wait_for(self.root / name, process)
            cancel_run(history(self.root)[0]["id"], self.root)
            output, errors = process.communicate(timeout=6)
            self.assertEqual(process.returncode, 130, errors)
            record = json.loads(output)
            self.assertEqual({t["name"]: t["status"] for t in record["tasks"]},
                             {"one": "interrupted", "two": "interrupted"})
            for task in record["tasks"]:
                self.assertEqual(task["attempts"][0]["status"], "interrupted")
            self.assertFalse((self.root / "after").exists())
            self.assertEqual(audit_state(self.root)["status"], "ok")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    def test_rejects_stale_running_record_without_matching_lock(self):
        run_id = "a" * 32
        directory = self.root / ".runledger" / "runs" / run_id
        directory.mkdir(parents=True)
        (directory / "record.json").write_text(json.dumps({"id": run_id, "status": "running", "started_at": "now", "tasks": []}))
        (directory.parent.parent / "lock").write_text("123\n" + "b" * 32 + "\n")
        with self.assertRaisesRegex(WorkflowError, "bloqueo activo"):
            cancel_run(run_id, self.root)
        self.assertFalse((directory / "cancel.request").exists())
        (directory.parent.parent / "lock").write_text("0\n" + run_id + "\n")
        with self.assertRaisesRegex(WorkflowError, "ya no está disponible"):
            cancel_run(run_id, self.root)
        self.assertFalse((directory / "cancel.request").exists())
        self.assertTrue(_process_alive(os.getpid()))
