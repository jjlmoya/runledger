import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestProfilerTests(unittest.TestCase):
    def test_reports_slowest_tests_and_preserves_failure_exit_code(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_sample.py"
            path.write_text("import unittest\n"
                            "class Sample(unittest.TestCase):\n"
                            "    def test_failure(self): self.fail('expected failure')\n"
                            "    def test_success(self): pass\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-m", "tools.profile_tests", "--start-directory", directory,
                                     "--top", "2"], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("FAILED (failures=1)", result.stderr)
            self.assertIn("Slowest 2 tests", result.stderr)
            self.assertIn("Sample.test_failure", result.stderr)
            self.assertIn("Sample.test_success", result.stderr)

    def test_rejects_nonpositive_top_before_discovery(self):
        result = subprocess.run([sys.executable, "-m", "tools.profile_tests", "--top", "0"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--top must be positive", result.stderr)

    def test_empty_discovery_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-m", "tools.profile_tests", "--start-directory", directory],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("No tests discovered", result.stderr)

    def test_missing_discovery_directory_reports_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            result = subprocess.run([sys.executable, "-m", "tools.profile_tests", "--start-directory", str(missing)],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Test discovery failed", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
