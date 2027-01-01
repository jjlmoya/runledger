import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CliDiagnosticsTests(unittest.TestCase):
    def test_missing_workflow_is_explained_in_english_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
            for command in ("doctor", "preview", "plan", "run", "validate"):
                with self.subTest(command=command):
                    result = subprocess.run([sys.executable, "-m", "runledger", command, "missing.json"],
                                            cwd=directory, env=env, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("Could not read", result.stderr)
                    self.assertIn("missing.json", result.stderr)
            self.assertEqual(list(Path(directory).iterdir()), [])
            spanish = subprocess.run([sys.executable, "-m", "runledger", "doctor", "missing.json", "--language", "es"],
                                     cwd=directory, env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(spanish.returncode, 2)
            self.assertIn("No se pudo leer", spanish.stderr)

    def test_unknown_run_has_an_actionable_message(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
            result = subprocess.run([sys.executable, "-m", "runledger", "report", "abcd", "--root", directory],
                                    cwd=directory, env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 2)
            self.assertIn("Unknown run: abcd", result.stderr)
