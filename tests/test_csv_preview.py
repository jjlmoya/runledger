import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CsvPreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_preview_matches_generated_report_without_writing(self):
        source = self.project / "measurements.csv"
        source.write_text("service;latency_ms\napi|west;1.25\napi|west;2.5\nworker;3\n", encoding="utf-8")
        args = ("--group-by", "service", "--sum-column", "latency_ms", "--delimiter", "auto")
        preview = self.cli("csv", "preview", source, *args)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        summary = self.cli("csv", "preview", source, *args, "--json")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertEqual(json.loads(summary.stdout)["rows"][0], {"group": "api|west", "count": 2, "sum": "3.75"})
        self.assertEqual(list(self.project.iterdir()), [source])
        init = self.cli("init", self.project, "--csv", source.name, *args, "--language", "en")
        self.assertEqual(init.returncode, 0, init.stderr)
        run = self.cli("run", self.project / "workflow.json", "report")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(preview.stdout, (self.project / "build/report.md").read_text(encoding="utf-8"))
        self.assertIn(r"api\|west", preview.stdout)

    def test_invalid_data_fails_without_writing(self):
        source = self.project / "data.csv"
        source.write_text("service,amount\napi,invalid\n", encoding="utf-8")
        for args in (("--group-by", "service", "--sum-column", "amount"),
                     ("--group-by", "service", "--sum-column", "service"),
                     ("--group-by", "missing")):
            with self.subTest(args=args):
                result = self.cli("csv", "preview", source, *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertEqual(list(self.project.iterdir()), [source])

    def test_counts_only(self):
        source = self.project / "data.csv"
        source.write_text("service,amount\napi,ignored\napi,also ignored\n", encoding="utf-8")
        result = self.cli("csv", "preview", source, "--group-by", "service", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["rows"], [{"group": "api", "count": 2}])
