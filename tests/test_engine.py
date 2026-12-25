import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.storage import history, show_run


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"

    def workflow(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def test_runs_dependencies_and_records_logs(self):
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('ok'); print('built')"],
                      "outputs": ["out"]},
            "read": {"argv": [sys.executable, "-c", "from pathlib import Path; print(Path('out').read_text())"],
                     "depends_on": ["build"], "inputs": ["out"]},
        })
        result = run_workflow(workflow, ["read"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual([task["name"] for task in result["tasks"]], ["build", "read"])
        log = self.root / ".runledger" / "runs" / result["id"] / "read.stdout"
        self.assertEqual(log.read_text().strip(), "ok")
        self.assertEqual(show_run(result["id"][:8], self.root), result)
        self.assertEqual(history(self.root), [result])

    def test_cache_checks_inputs_and_current_outputs(self):
        (self.root / "source").write_text("one")
        workflow = self.workflow({
            "build": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
                "inputs": ["source"], "outputs": ["out"], "cache": True,
            }
        })
        first = run_workflow(workflow)["tasks"][0]
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(first["cache"]["reason"], "missing_entry")
        cached = run_workflow(workflow)["tasks"][0]
        self.assertEqual(cached["status"], "cached")
        self.assertEqual(cached["cache"]["reason"], "hit")
        (self.root / "out").write_text("tampered")
        repaired = run_workflow(workflow)["tasks"][0]
        self.assertEqual(repaired["status"], "succeeded")
        self.assertEqual(repaired["cache"], {"reason": "changed_outputs", "paths": ["out"]})
        (self.root / "source").write_text("two")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "two")
        forced = run_workflow(workflow, use_cache=False)["tasks"][0]
        self.assertEqual(forced["status"], "succeeded")
        self.assertEqual(forced["cache"]["reason"], "forced")

    def test_failure_stops_dependents_and_preserves_stderr(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "import sys; print('problem', file=sys.stderr); sys.exit(7)"]},
            "later": {"argv": [sys.executable, "-c", "raise Exception()"], "depends_on": ["fail"]},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["returncode"], 7)
        stderr = self.root / ".runledger" / "runs" / result["id"] / "fail.stderr"
        self.assertIn("problem", stderr.read_text())

    def test_missing_input_or_output_fails(self):
        for fields in ({"inputs": ["missing"]}, {"outputs": ["missing"]}):
            with self.subTest(fields=fields):
                workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"], **fields}})
                result = run_workflow(workflow)
                self.assertEqual(result["status"], "failed")
                self.assertIn("ausente", result["tasks"][0]["error"])

    def test_input_changes_during_execution_are_not_cached(self):
        (self.root / "source").write_text("before")
        workflow = self.workflow({
            "build": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('source').write_text('after'); Path('out').write_text('result')"],
                "inputs": ["source"], "outputs": ["out"], "cache": True,
            }
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        task = result["tasks"][0]
        self.assertIn("inputs", task["snapshot_changes"])
        self.assertIn("cambiaron", task["error"])
        self.assertFalse(list((self.root / ".runledger" / "cache").glob("*.json")))
        self.assertEqual((self.root / "out").read_text(), "result")

    def test_dependency_output_changed_before_consumer_is_rejected(self):
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('original')"],
                      "outputs": ["out"]},
            "mutate": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('changed')"],
                       "depends_on": ["build"]},
            "consume": {"argv": [sys.executable, "-c", "open('ran', 'w').close()"],
                        "depends_on": ["build", "mutate"]},
        })
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                result = run_workflow(workflow, jobs=jobs)
                task = result["tasks"][-1]
                self.assertEqual(result["status"], "failed")
                self.assertEqual(task["snapshot_changes"], ["dependencies"])
                self.assertIn("build", task["error"])
                self.assertFalse((self.root / "ran").exists())

    def test_dependency_output_changed_during_consumer_is_not_cached(self):
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('original')"],
                      "outputs": ["out"]},
            "consume": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('changed'); Path('result').write_text('x')"],
                        "depends_on": ["build"], "outputs": ["result"], "cache": True},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["tasks"][-1]["snapshot_changes"], ["dependencies"])
        self.assertFalse(list((self.root / ".runledger" / "cache").glob("*.json")))

    def test_timeout_is_recorded(self):
        workflow = self.workflow({
            "slow": {"argv": [sys.executable, "-c", "import time; time.sleep(2)", "secret-argument"], "timeout": 0.1},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertIn("Tiempo límite agotado", result["tasks"][0]["error"])
        self.assertIn("0.1 s", result["tasks"][0]["error"])
        self.assertNotIn("secret-argument", result["tasks"][0]["error"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest)],
                             capture_output=True, text=True)
        self.assertEqual(cli.returncode, 1)
        self.assertNotIn("secret-argument", cli.stdout + cli.stderr)

    def test_arguments_are_passed_without_a_shell(self):
        workflow = self.workflow({
            "echo": {"argv": [sys.executable, "-c", "import sys; print(sys.argv[1])", "$(touch injected)"]},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "succeeded")
        self.assertFalse((self.root / "injected").exists())

    def test_retries_record_attempts_and_cache_success(self):
        script = ("from pathlib import Path; import sys; p=Path('count'); "
                  "n=int(p.read_text())+1 if p.exists() else 1; p.write_text(str(n)); "
                  "print(n, flush=True); sys.exit(7) if n == 1 else Path('out').write_text('ok')")
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", script],
                                            "outputs": ["out"], "cache": True, "retries": 2}})
        run = run_workflow(workflow)
        task = run["tasks"][0]
        self.assertEqual(task["status"], "succeeded")
        self.assertEqual([(a["status"], a["returncode"]) for a in task["attempts"]],
                         [("failed", 7), ("succeeded", 0)])
        self.assertEqual(task["provenance"]["retries"], 2)
        log = self.root / ".runledger" / "runs" / run["id"] / task["stdout"]
        self.assertEqual(log.read_text().splitlines(), ["1", "2"])
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        changed = self.workflow({"build": {"argv": [sys.executable, "-c", script],
                                           "outputs": ["out"], "cache": True, "retries": 1}})
        rerun = run_workflow(changed)["tasks"][0]
        self.assertNotEqual(task["fingerprint"], rerun["fingerprint"])
        self.assertEqual(rerun["status"], "succeeded")

    def test_retries_exhausted_and_timeout(self):
        workflow = self.workflow({"fail": {"argv": [sys.executable, "-c", "raise SystemExit(4)"], "retries": 1}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(task["status"], "failed")
        self.assertEqual([a["returncode"] for a in task["attempts"]], [4, 4])
        workflow = self.workflow({"slow": {"argv": [sys.executable, "-c", "import time; time.sleep(2)"],
                                           "timeout": 0.1, "retries": 1}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual([a["status"] for a in task["attempts"]], ["timeout", "timeout"])
        self.assertIn("Tiempo límite agotado", task["error"])

    def test_total_timeout_stops_running_attempt_and_prevents_retries(self):
        workflow = self.workflow({"slow": {"argv": [sys.executable, "-c", "import time; time.sleep(20)"],
                                           "total_timeout": 0.15, "timeout": 10, "retries": 3}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(task["status"], "failed")
        self.assertIn("Tiempo límite total agotado", task["error"])
        self.assertEqual([attempt["status"] for attempt in task["attempts"]], ["timeout"])
        self.assertEqual(task["provenance"]["total_timeout"], 0.15)

    def test_total_timeout_limits_retry_delay(self):
        workflow = self.workflow({"fail": {"argv": [sys.executable, "-c", "raise SystemExit(2)"],
                                           "total_timeout": 0.15, "retries": 3, "retry_delay": 30}})
        with patch("runledger.execution.run_process", return_value=2) as process:
            task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(process.call_count, 1)
        self.assertEqual(task["status"], "failed")
        self.assertIn("Tiempo límite total agotado", task["error"])
        self.assertEqual([attempt["status"] for attempt in task["attempts"]], ["failed"])
        self.assertLess(task["elapsed_seconds"], 5)

    def test_total_timeout_allows_recovery_and_changes_cache_key(self):
        script = "from pathlib import Path; Path('out').write_text('ok')"
        config = {"argv": [sys.executable, "-c", script], "outputs": ["out"], "cache": True,
                  "total_timeout": 10, "retries": 1}
        workflow = self.workflow({"build": config})
        with patch("runledger.execution.run_process", side_effect=[2, 0]):
            (self.root / "out").write_text("ok")
            first = run_workflow(workflow)["tasks"][0]
        self.assertEqual([attempt["status"] for attempt in first["attempts"]], ["failed", "succeeded"])
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        config["total_timeout"] = 20
        second = run_workflow(self.workflow({"build": config}))["tasks"][0]
        self.assertEqual(second["status"], "succeeded")
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])

    def test_total_timeout_preserves_cancellation_during_retry_delay(self):
        workflow = self.workflow({"fail": {"argv": [sys.executable, "-c", "raise SystemExit(2)"],
                                           "total_timeout": 10, "retries": 1, "retry_delay": 30}})
        with patch("runledger.execution.run_process", return_value=2), \
             patch("runledger.execution.time.monotonic", return_value=10.1), \
             patch("runledger.control.Cancellation.wait", return_value=True) as wait:
            task = run_workflow(workflow, jobs=2)["tasks"][0]
        self.assertEqual(task["status"], "interrupted")
        self.assertLessEqual(wait.call_args.args[0], 10)

    def test_retries_stop_when_inputs_change(self):
        (self.root / "source").write_text("before")
        script = "from pathlib import Path; Path('source').write_text('after'); raise SystemExit(3)"
        workflow = self.workflow({"fail": {"argv": [sys.executable, "-c", script],
                                           "inputs": ["source"], "retries": 2}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(len(task["attempts"]), 1)
        self.assertIn("inputs", task["snapshot_changes"])

    def test_retry_can_recover_from_timeout(self):
        workflow = self.workflow({"slow": {"argv": [sys.executable, "-c", "pass"],
                                           "timeout": 1, "retries": 1}})
        with patch("runledger.execution.run_process", side_effect=[subprocess.TimeoutExpired("task", 1), 0]) as process:
            task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(process.call_count, 2)
        self.assertEqual(task["status"], "succeeded")
        self.assertEqual([a["status"] for a in task["attempts"]], ["timeout", "succeeded"])

    def test_retry_delay_and_snapshot_check_after_wait(self):
        source = self.root / "source"
        source.write_text("before")
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", "raise SystemExit(1)"],
                                             "inputs": ["source"], "retries": 1, "retry_delay": 0.25}})
        with patch("runledger.execution.run_process", return_value=1) as process, \
             patch("runledger.control.Cancellation.wait", side_effect=lambda _: source.write_text("after") and False) as sleep:
            task = run_workflow(workflow)["tasks"][0]
        sleep.assert_called_once_with(0.25)
        self.assertEqual(process.call_count, 1)
        self.assertIn("inputs", task["snapshot_changes"])
        self.assertEqual(task["provenance"]["retry_delay"], 0.25)

    def test_parallel_retry_delay_can_be_cancelled(self):
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", "raise SystemExit(1)"],
                                             "retries": 2, "retry_delay": 3600}})
        with patch("runledger.control.Cancellation.wait", return_value=True) as wait, \
             patch("runledger.execution.run_process", return_value=1) as process:
            task = run_workflow(workflow, jobs=2)["tasks"][0]
        wait.assert_called_once_with(3600)
        self.assertEqual(process.call_count, 1)
        self.assertEqual(task["status"], "interrupted")
        self.assertIn("cancelada", task["error"])

    def test_retry_delay_is_outside_process_timeout(self):
        script = ("from pathlib import Path; import sys; p=Path('first'); "
                  "first=not p.exists(); p.touch(); sys.exit(1 if first else 0)")
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", script],
                                           "timeout": 1, "retries": 1, "retry_delay": 0.12}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(task["status"], "succeeded")
        self.assertEqual(len(task["attempts"]), 2)
        self.assertGreaterEqual(task["elapsed_seconds"], 0.12)

    def test_retry_codes_stop_on_permanent_failures(self):
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", "raise SystemExit(2)"],
                                           "retries": 3, "retry_codes": [7]}})
        task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["returncode"], 2)
        self.assertEqual(len(task["attempts"]), 1)
        self.assertEqual(task["provenance"]["retry_codes"], [7])
        with patch("runledger.execution.run_process", side_effect=[7, 0]) as process:
            task = run_workflow(workflow)["tasks"][0]
        self.assertEqual(process.call_count, 2)
        self.assertEqual(task["status"], "succeeded")

    def test_empty_retry_codes_still_retries_timeouts(self):
        workflow = self.workflow({"build": {"argv": [sys.executable, "-c", "pass"],
                                           "retries": 1, "retry_codes": [], "timeout": 1}})
        with patch("runledger.execution.run_process", side_effect=[subprocess.TimeoutExpired("task", 1), 0]):
            task = run_workflow(workflow)["tasks"][0]
        self.assertEqual([attempt["status"] for attempt in task["attempts"]], ["timeout", "succeeded"])


if __name__ == "__main__":
    unittest.main()
