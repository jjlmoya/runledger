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
from runledger.process import _stop_process, run_process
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
