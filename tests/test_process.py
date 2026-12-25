import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock, call, patch

from runledger.model import WorkflowError
from runledger.dashboard import public_task_logs
from runledger.logs import task_log_paths
from runledger.process import _stop_process, _stop_windows_tree, run_process
from runledger.storage import history


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def wait_for(self, marker):
        deadline = time.monotonic() + 4
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.exists())

    def test_windows_tree_termination_uses_system_tool_and_tolerates_failure(self):
        process = Mock(pid=123)
        process.poll.return_value = None
        with patch.dict(os.environ, {"SystemRoot": str(self.root)}, clear=True):
            with patch("runledger.process.subprocess.run", side_effect=OSError()) as run:
                _stop_windows_tree(process)
        self.assertEqual(run.call_args.args[0], [str(self.root / "System32" / "taskkill.exe"),
                                                "/PID", "123", "/T", "/F"])
        self.assertEqual(run.call_args.kwargs["timeout"], 5)
        process.poll.return_value = 0
        with patch("runledger.process.subprocess.run") as run:
            _stop_windows_tree(process)
        run.assert_not_called()

    def test_running_task_logs_are_available_as_snapshots(self):
        script = (
            "import sys,time; from pathlib import Path; "
            "print('working', flush=True); print('detail', file=sys.stderr, flush=True); "
            "Path('ready').touch(); deadline=time.monotonic()+10; "
            "exec(\"while not Path('release').exists() and time.monotonic()<deadline:\\n time.sleep(.02)\"); "
            "print('done', flush=True)"
        )
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"slow": {"argv": [sys.executable, "-c", script]}}}))
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(manifest), "--jobs", "2"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        follower = None
        try:
            self.wait_for(self.root / "ready")
            run = history(self.root)[0]
            self.assertEqual(run["status"], "running")
            task, paths = task_log_paths(run["id"], "slow", self.root)
            self.assertEqual(task["status"], "running")
            self.assertEqual([name for name, _ in paths], ["stdout", "stderr"])
            snapshot = public_task_logs(run["id"], "slow", self.root)
            self.assertEqual([stream["text"].strip() for stream in snapshot["streams"]], ["working", "detail"])
            cli = subprocess.run([sys.executable, "-m", "runledger", "logs", run["id"], "slow",
                                  "--root", str(self.root)], capture_output=True, text=True, timeout=5, check=True)
            self.assertIn("working", cli.stdout)
            self.assertIn("detail", cli.stdout)
            follower = subprocess.Popen([sys.executable, "-m", "runledger", "logs", run["id"], "slow",
                                         "--root", str(self.root), "--stream", "stdout", "--follow"],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    first = pool.submit(follower.stdout.readline).result(timeout=5)
                except BaseException:
                    follower.kill()
                    raise
            self.assertEqual(first.strip(), b"working")
            (self.root / "release").touch()
            output, errors = follower.communicate(timeout=5)
            self.assertEqual(follower.returncode, 0, errors)
            self.assertEqual(output.strip(), b"done")
        finally:
            (self.root / "release").touch()
            if follower is not None and follower.poll() is None:
                follower.kill()
                follower.wait()
            try:
                process.communicate(timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        self.assertEqual(process.returncode, 0)
        self.assertEqual(public_task_logs(run["id"], "slow", self.root)["status"], "succeeded")

    @unittest.skipUnless(os.name == "posix", "Grupos de procesos POSIX")
    def test_inaccessible_group_probe_does_not_mask_timeout(self):
        process = Mock(pid=123)
        process.poll.return_value = 0
        with patch("runledger.process.os.killpg", side_effect=[None, PermissionError()]) as kill_group:
            _stop_process(process, group=True)
        self.assertEqual(kill_group.call_args_list, [call(123, signal.SIGTERM), call(123, 0)])
        process.kill.assert_not_called()
        process.wait.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "Grupos de procesos POSIX")
    def test_inaccessible_group_falls_back_to_direct_child(self):
        process = Mock(pid=123)
        process.poll.return_value = None
        with patch("runledger.process.os.killpg", side_effect=PermissionError()):
            _stop_process(process, group=True)
        process.kill.assert_called_once()
        process.wait.assert_called_once()

    def test_cancellation_stops_a_running_child(self):
        cancelled = Event()
        marker = self.root / "started"
        argv = (sys.executable, "-c", "import time; from pathlib import Path; Path('started').touch(); time.sleep(20)")
        with (self.root / "out").open("wb") as out, (self.root / "err").open("wb") as err:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(run_process, argv, cwd=self.root, env=dict(os.environ),
                                     stdout=out, stderr=err, timeout=8, cancelled=cancelled)
                try:
                    self.wait_for(marker)
                finally:
                    cancelled.set()
                with self.assertRaisesRegex(WorkflowError, "cancelada"):
                    future.result(timeout=4)

    @unittest.skipIf(os.name == "nt", "SIGINT requiere POSIX")
    def test_interrupting_parallel_run_records_interruption(self):
        script = "import time; from pathlib import Path; Path('started').touch(); time.sleep(20)"
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "slow": {"argv": [sys.executable, "-c", script]},
            "other": {"argv": [sys.executable, "-c", "import time; time.sleep(20)"]},
        }}))
        process = subprocess.Popen(
            [sys.executable, "-m", "runledger", "run", str(manifest), "--jobs", "2"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        try:
            self.wait_for(self.root / "started")
            process.send_signal(signal.SIGINT)
            process.communicate(timeout=5)
            self.assertEqual(process.returncode, 130)
            self.assertEqual(history(self.root)[0]["status"], "interrupted")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


if __name__ == "__main__":
    unittest.main()
