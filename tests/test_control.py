import json
import os
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.bundle import diagnose_bundle, export_bundle, inspect_bundle
from runledger.control import Cancellation, RunCancelled, _process_alive, cancel_run
from runledger.diagnose import diagnose_record
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.report import render_report
from runledger.reproducibility import check_reproducibility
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

    def test_stale_workflow_is_rejected_before_creating_state(self):
        path = self.manifest({"task": {"argv": [sys.executable, "-c", "pass"]}})
        workflow = load_workflow(path)
        path.write_text('{"tasks": {}}', encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "flujo cambió"):
            run_workflow(workflow)
        self.assertFalse((self.root / ".runledger").exists())
        path.unlink()
        with self.assertRaises(WorkflowError):
            run_workflow(workflow)

    def test_workflow_changes_interrupt_active_runs_and_preserve_evidence(self):
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                marker = self.root / "started"
                marker.unlink(missing_ok=True)
                path = self.manifest({
                    "slow": {"argv": [sys.executable, "-c",
                        "from pathlib import Path; import time; Path('started').touch(); time.sleep(20)"]},
                    "after": {"argv": [sys.executable, "-c", "open('unexpected','w').close()"],
                              "depends_on": ["slow"]},
                })
                workflow = load_workflow(path)
                results, errors = [], []

                def run():
                    try:
                        results.append(run_workflow(workflow, jobs=jobs))
                    except BaseException as exc:
                        errors.append(exc)

                thread = Thread(target=run)
                thread.start()
                try:
                    deadline = time.monotonic() + 8
                    while not marker.exists() and thread.is_alive() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(marker.exists())
                    path.write_text('{"tasks": {}}', encoding="utf-8")
                    thread.join(timeout=8)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(errors, [])
                    record = results[0]
                    self.assertEqual((record["status"], record["interruption"]), ("interrupted", "workflow_changed"))
                    self.assertEqual(record["tasks"][0]["status"], "interrupted")
                    self.assertFalse((self.root / "unexpected").exists())
                    self.assertEqual(audit_state(self.root)["status"], "ok")
                    archive = self.root / f"run-{jobs}.zip"
                    export_bundle(record["id"], archive, self.root)
                    self.assertEqual(inspect_bundle(archive)["summary"]["interruption"], "workflow_changed")
                finally:
                    thread.join(timeout=22)

    def test_final_source_check_catches_changes_after_last_task(self):
        path = self.manifest({"task": {"argv": [sys.executable, "-c", "pass"]}})

        def change_on_finish(event):
            if event["event"] == "task_finished":
                path.write_text('{"tasks": {}}', encoding="utf-8")

        record = run_workflow(load_workflow(path), on_event=change_on_finish)
        self.assertEqual((record["status"], record["interruption"]), ("interrupted", "workflow_changed"))
        self.assertEqual(record["tasks"][0]["status"], "succeeded")
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_final_output_check_catches_changes_after_a_task_finishes(self):
        path = self.manifest({
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('original')"], "outputs": ["out"], "cache": True},
            "other": {"argv": [sys.executable, "-c", "pass"]},
        })
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                def change_output(event):
                    if event["event"] == "task_finished" and event["task"] == "build":
                        (self.root / "out").unlink()

                record = run_workflow(load_workflow(path), jobs=jobs, on_event=change_output)
                self.assertEqual((record["status"], record["interruption"]), ("interrupted", "outputs_changed"))
                self.assertEqual(record["changed_outputs"], {"build": ["out"]})
                self.assertEqual(audit_state(self.root)["status"], "ok")
                self.assertIn("Outputs changed before the run finished", render_report(record["id"], self.root, language="en"))
                archive = self.root / f"outputs-{jobs}.zip"
                export_bundle(record["id"], archive, self.root)
                self.assertEqual(inspect_bundle(archive)["summary"]["interruption"], "outputs_changed")
                portable = diagnose_bundle(archive)
                self.assertEqual(portable["interruption"], "outputs_changed")
                self.assertNotIn("interruption_tasks", portable)

    def test_cancellation_during_final_output_check_is_respected(self):
        path = self.manifest({"task": {"argv": [sys.executable, "-c", "pass"]}})
        stop = Event()

        def cancel_during_check(*_):
            stop.set()
            return {"task": ["out"]}

        with patch("runledger.engine._changed_outputs", side_effect=cancel_during_check):
            record = run_workflow(load_workflow(path), cancel_event=stop)
        self.assertEqual((record["status"], record["interruption"]), ("interrupted", "cancel_requested"))
        self.assertNotIn("changed_outputs", record)

    def test_final_fingerprint_check_detects_inputs_changed_by_later_tasks(self):
        (self.root / "source").write_text("before", encoding="utf-8")
        path = self.manifest({
            "read": {"argv": [sys.executable, "-c", "from pathlib import Path; "
                "Path('result').write_text(Path('source').read_text())"],
                "inputs": ["source"], "outputs": ["result"], "cache": True},
            "change": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('source').write_text('after')"],
                       "depends_on": ["read"]},
        })
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                (self.root / "source").write_text("before", encoding="utf-8")
                record = run_workflow(load_workflow(path), jobs=jobs)
                self.assertEqual((record["status"], record["interruption"]), ("interrupted", "fingerprint_unverified"))
                checks = {task["name"]: task for task in record["fingerprint_checks"]}
                self.assertIn("inputs", checks["read"]["fields"])
                self.assertEqual(checks["read"]["paths"], ["source"])
                self.assertEqual(checks["change"]["reason"], "dependency_changed")
                self.assertEqual(audit_state(self.root)["status"], "ok")
                archive = self.root / f"fingerprints-{jobs}.zip"
                export_bundle(record["id"], archive, self.root)
                self.assertEqual(inspect_bundle(archive)["summary"]["interruption"], "fingerprint_unverified")
                resumed = run_workflow(load_workflow(path), jobs=jobs, resume=record["id"])
                self.assertEqual(resumed["status"], "succeeded")
                self.assertEqual((self.root / "result").read_text(encoding="utf-8"), "after")

    def test_final_check_explains_missing_environment_without_sharing_values(self):
        path = self.manifest({"build": {"argv": [sys.executable, "-c", "pass"],
                                        "pass_env": ["RUNLEDGER_FINAL_CHECK_TOKEN"]}})

        def verify_without_variable(record, workflow):
            with patch.dict(os.environ):
                os.environ.pop("RUNLEDGER_FINAL_CHECK_TOKEN", None)
                return check_reproducibility(record, workflow)

        with patch.dict(os.environ, {"RUNLEDGER_FINAL_CHECK_TOKEN": "private-value"}), \
                patch("runledger.engine.check_reproducibility", side_effect=verify_without_variable):
            record = run_workflow(load_workflow(path))
        self.assertEqual(record["interruption"], "fingerprint_unverified")
        self.assertEqual(record["fingerprint_checks"][0]["variables"], ["RUNLEDGER_FINAL_CHECK_TOKEN"])
        self.assertEqual(diagnose_record(record)["interruption_tasks"][0]["variables"], ["RUNLEDGER_FINAL_CHECK_TOKEN"])
        archive = self.root / "environment.zip"
        export_bundle(record["id"], archive, self.root)
        self.assertNotIn("RUNLEDGER_FINAL_CHECK_TOKEN", json.dumps(diagnose_bundle(archive)))
        self.assertNotIn("private-value", json.dumps(record))

    def test_external_cancel_event_stops_serial_and_parallel_runs_before_start(self):
        path = self.manifest({"task": {"argv": [sys.executable, "-c", "open('unexpected', 'w').close()"]}})
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                stop = Event()
                stop.set()
                record = run_workflow(load_workflow(path), jobs=jobs, cancel_event=stop)
                self.assertEqual(record["status"], "interrupted")
                self.assertEqual(record["interruption"], "cancel_requested")
                self.assertEqual(record["tasks"], [])
                self.assertFalse((self.root / "unexpected").exists())
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_keyboard_interrupt_records_cancellation_reason(self):
        path = self.manifest({"task": {"argv": [sys.executable, "-c", "pass"]}})
        with patch("runledger.execution.run_process", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                run_workflow(load_workflow(path))
        record = history(self.root)[0]
        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["interruption"], "cancel_requested")
        self.assertEqual(record["tasks"][0]["status"], "interrupted")
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_run_timeout_interrupts_tasks_and_can_resume(self):
        path = self.manifest({
            "done": {"argv": [sys.executable, "-c", "pass"], "outputs": ["out"], "cache": True},
            "slow": {"argv": [sys.executable, "-c", "import time; time.sleep(10)"], "depends_on": ["done"]},
            "after": {"argv": [sys.executable, "-c", "open('bad', 'w').close()"], "depends_on": ["slow"]},
        })
        # The first task creates a reusable output before the deadline.
        data = json.loads(path.read_text())
        data["tasks"]["done"]["argv"][-1] = "open('out', 'w').write('ok')"
        path.write_text(json.dumps(data))
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                record = run_workflow(load_workflow(path), jobs=jobs, run_timeout=2)
                self.assertEqual(record["status"], "interrupted")
                self.assertEqual(record["interruption"], "run_timeout")
                self.assertEqual(record["options"]["run_timeout"], 2)
                self.assertEqual(record["tasks"][-1]["status"], "interrupted")
                self.assertFalse((self.root / "bad").exists())
                self.assertEqual(audit_state(self.root)["status"], "ok")
                data["tasks"]["slow"]["argv"][-1] = "pass"
                path.write_text(json.dumps(data))
                resumed = run_workflow(load_workflow(path), resume=record["id"])
                self.assertEqual(resumed["status"], "succeeded")
                self.assertEqual(resumed["tasks"][0]["status"], "resumed")
                (self.root / "bad").unlink()
                data["tasks"]["slow"]["argv"][-1] = "import time; time.sleep(10)"
                path.write_text(json.dumps(data))

    def test_run_timeout_cli_and_validation(self):
        path = self.manifest({"slow": {"argv": [sys.executable, "-c", "import time; time.sleep(10)"]}})
        command = [sys.executable, "-m", "runledger", "run", str(path), "--json", "--run-timeout"]
        for value in ("0", "-1", "nan", "inf"):
            result = subprocess.run([*command, value], capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
        invalid_selection = subprocess.run([*command, "nan", "--affected", "unmatched"], capture_output=True)
        self.assertEqual(invalid_selection.returncode, 2)
        self.assertFalse((self.root / ".runledger").exists())
        result = subprocess.run([*command, "0.3"], capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertEqual(json.loads(result.stdout)["interruption"], "run_timeout")

    def test_run_timeout_interrupts_retry_delay(self):
        path = self.manifest({"retry": {"argv": [sys.executable, "-c", "raise SystemExit(1)"],
                                        "retries": 3, "retry_delay": 10}})
        record = run_workflow(load_workflow(path), run_timeout=2)
        self.assertEqual(record["interruption"], "run_timeout")
        self.assertEqual(len(record["tasks"][0]["attempts"]), 1)
        self.assertEqual(record["tasks"][0]["status"], "interrupted")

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
