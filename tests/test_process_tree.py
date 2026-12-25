import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from runledger.process import run_process


@unittest.skipUnless(os.name == "posix", "Grupos de procesos POSIX")
class ProcessGroupTests(unittest.TestCase):
    def test_timeout_stops_descendants_even_if_they_ignore_termination(self):
        child = (
            "import signal,time; from pathlib import Path; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "p=Path('heartbeat'); end=time.monotonic()+5; "
            "exec(\"while time.monotonic()<end:\\n with p.open('a') as f: f.write('x')\\n time.sleep(.03)\")"
        )
        parent = (
            "import subprocess,sys,time; "
            f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(20)"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (root / "out").open("wb") as out, (root / "err").open("wb") as err:
                with self.assertRaises(subprocess.TimeoutExpired):
                    run_process((sys.executable, "-c", parent), cwd=root, env=dict(os.environ),
                                stdout=out, stderr=err, timeout=1)
            heartbeat = root / "heartbeat"
            self.assertTrue(heartbeat.exists(), (root / "err").read_text())
            size = heartbeat.stat().st_size
            time.sleep(0.2)
            self.assertEqual(heartbeat.stat().st_size, size)


@unittest.skipUnless(os.name == "nt", "Windows process trees")
class WindowsProcessTreeTests(unittest.TestCase):
    def test_timeout_stops_descendants(self):
        child = ("import time; from pathlib import Path; p=Path('heartbeat'); "
                 "end=time.monotonic()+15; "
                 "exec(\"while time.monotonic()<end:\\n with p.open('a') as f: f.write('x')\\n time.sleep(.05)\")")
        parent = ("import subprocess,sys,time; "
                  f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(20)")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (root / "out").open("wb") as out, (root / "err").open("wb") as err:
                with self.assertRaises(subprocess.TimeoutExpired):
                    run_process((sys.executable, "-c", parent), cwd=root, env=dict(os.environ),
                                stdout=out, stderr=err, timeout=3)
            heartbeat = root / "heartbeat"
            self.assertTrue(heartbeat.exists(), (root / "err").read_text())
            size = heartbeat.stat().st_size
            time.sleep(0.3)
            self.assertEqual(heartbeat.stat().st_size, size)


if __name__ == "__main__":
    unittest.main()
