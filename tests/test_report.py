import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.fingerprint import digest_file
from runledger.model import load_workflow
from runledger.report import render_report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "source").write_text("input")
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "first": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; print('stdout-secret'); Path('out').write_text('ok')",
                         "argument-secret"],
                "inputs": ["source"], "outputs": ["out"], "env": {"TOKEN": "env-secret"}, "cache": True,
            },
            "second": {
                "argv": [sys.executable, "-c", "from pathlib import Path; Path('final').write_text('done')"],
                "depends_on": ["first"], "inputs": ["out"], "outputs": ["final"],
            },
        }}), encoding="utf-8")
        self.record = run_workflow(load_workflow(manifest))
        self.path = self.root / ".runledger" / "runs" / self.record["id"] / "record.json"

    def test_report_contains_evidence_without_commands_or_logs(self):
        report = render_report(self.record["id"][:8], self.root)
        self.assertIn(self.record["id"], report)
        self.assertIn(self.record["workflow"]["sha256"], report)
        self.assertIn(digest_file(self.root / "source"), report)
        self.assertIn(digest_file(self.root / "final"), report)
        self.assertIn(self.record["tasks"][0]["fingerprint"], report)
        self.assertIn("#### Dependencias", report)
        self.assertIn("#### Entradas", report)
        self.assertIn("#### Salidas", report)
        for secret in ("argument-secret", "env-secret", "stdout-secret", "TOKEN", str(self.root)):
            self.assertNotIn(secret, report)
        result = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"],
                                 "--root", str(self.root)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, report)

    def test_report_is_utf8_even_with_a_legacy_stdout_encoding(self):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "cp1252"
        result = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"],
                                 "--root", str(self.root)], capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode("utf-8"), render_report(self.record["id"], self.root))

    def test_escapes_markdown_and_handles_legacy_provenance(self):
        first = self.record["tasks"][0]
        first["provenance"]["inputs"] = {"<script>|\n# injected\x1b": "a" * 64}
        self.record["tasks"][1].pop("provenance")
        self.path.write_text(json.dumps(self.record), encoding="utf-8")
        report = render_report(self.record["id"], self.root)
        self.assertIn("&lt;script&gt;\\|", report)
        self.assertIn("\\# injected", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("\x1b", report)
        self.assertNotIn("\n# injected", report)

    def test_unknown_run_returns_usage_error(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "report", "ffff",
                                 "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("desconocida", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_report_includes_attempts_without_extra_fields(self):
        self.record["tasks"][0]["attempts"] = [
            {"number": 1, "status": "failed", "returncode": 7, "elapsed_seconds": 0.2, "secret": "hidden"},
            {"number": 2, "status": "succeeded", "returncode": 0, "elapsed_seconds": 0.1},
        ]
        self.path.write_text(json.dumps(self.record), encoding="utf-8")
        report = render_report(self.record["id"], self.root)
        self.assertIn("#### Intentos", report)
        self.assertIn("| 1 | failed | 7 | 0.2 |", report)
        self.assertIn("| 2 | succeeded | 0 | 0.1 |", report)
        self.assertNotIn("hidden", report)


if __name__ == "__main__":
    unittest.main()
