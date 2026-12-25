import shutil
import subprocess
import unittest
from pathlib import Path


class DashboardLiveTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for dashboard JavaScript tests")
    def test_live_refresh(self):
        script = Path(__file__).with_name("dashboard_live.test.cjs")
        # node:test runs in this process when invoked as a script. Avoid an
        # extra test-runner child and allow slower hosted Windows runners.
        result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
