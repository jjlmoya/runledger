import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.csv_inspect import inspect_csv
from runledger.csv_report import DELIMITERS, read_columns


ROOT = Path(__file__).resolve().parents[1]


class CsvDelimiterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=ROOT,
                              capture_output=True, encoding="utf-8", timeout=30)

    def write_csv(self, path, separator, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream, delimiter=separator).writerows(rows)

    def test_inspection_supports_each_separator_and_quoted_fields(self):
        for name, separator in DELIMITERS.items():
            with self.subTest(delimiter=name):
                path = self.root / (name + ".csv")
                self.write_csv(path, separator, [["region", "amount"], ["North" + separator + "West", "2.5"]])
                result = self.cli("csv", "inspect", path, "--delimiter", name, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual(data["delimiter"], name)
                self.assertEqual([c["observed_type"] for c in data["columns"]], ["text", "numeric"])
                self.assertEqual(read_columns(path, name), ["region", "amount"])
                self.assertEqual(inspect_csv(path, delimiter=name)["sampled_rows"], 1)

    def test_reports_use_selected_separator_for_all_input_modes(self):
        for mode, name in (("file", "semicolon"), ("directory", "tab"), ("glob", "pipe")):
            with self.subTest(mode=mode):
                project = self.root / mode
                separator = DELIMITERS[name]
                source = project / "exports" / "first.csv"
                rows = [["region", "amount"], ["North" + separator + "West", "2.5"], ["North", "1.5"]]
                self.write_csv(source, separator, rows)
                selection = {"file": ["--csv", "exports/first.csv"],
                             "directory": ["--csv-directory", "exports"],
                             "glob": ["--csv-glob", "exports/**/*.csv"]}[mode]
                created = self.cli("init", project, *selection, "--delimiter", name, "--group-by", "region",
                                   "--sum-column", "amount", "--language", "en")
                self.assertEqual(created.returncode, 0, created.stderr)
                workflow = project / "workflow.json"
                first = self.cli("run", workflow, "report", "--json")
                self.assertEqual(first.returncode, 0, first.stderr)
                second = self.cli("run", workflow, "report", "--json")
                self.assertEqual([t["status"] for t in json.loads(second.stdout)["tasks"]], ["cached", "cached"])
                self.assertIn("2.5", (project / "build/report.md").read_text(encoding="utf-8"))
                self.write_csv(source, separator, [["region", "amount"], ["North", "7"]])
                changed = self.cli("run", workflow, "report", "--json")
                self.assertEqual(changed.returncode, 0, changed.stderr)
                self.assertIn("| North | 1 | 7 |", (project / "build/report.md").read_text(encoding="utf-8"))

    def test_default_suggests_other_separator_without_changing_it(self):
        path = self.root / "data.csv"
        self.write_csv(path, ";", [["region", "amount"], ["North", "2"]])
        result = self.cli("csv", "inspect", path)
        self.assertIn("--delimiter semicolon", result.stdout)
        self.assertEqual(inspect_csv(path)["possible_delimiters"], ["semicolon"])
        invalid = self.cli("init", self.root, "--script", "missing.py", "--delimiter", "tab", "--language", "en")
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("--delimiter requires", invalid.stderr)
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertEqual(self.cli("csv", "inspect", path, "--delimiter", "invalid").returncode, 2)

    def test_invalid_or_mismatched_separator_does_not_create_files(self):
        path = self.root / "data.csv"
        self.write_csv(path, ";", [["region", "amount"], ["North", "2"]])
        failed = self.cli("init", self.root, "--csv", "data.csv", "--group-by", "region", "--language", "en")
        self.assertEqual(failed.returncode, 2)
        self.assertFalse((self.root / "workflow.json").exists())
        with self.assertRaises(ValueError):
            read_columns(path, "invalid")

    def test_auto_resolves_and_persists_each_separator(self):
        for name, separator in DELIMITERS.items():
            with self.subTest(delimiter=name):
                project = self.root / name
                path = project / "exports" / "data.csv"
                self.write_csv(path, separator, [["region", "amount"], ["North", "2"]])
                inspected = self.cli("csv", "inspect", path, "--delimiter", "auto", "--json")
                self.assertEqual(inspected.returncode, 0, inspected.stderr)
                self.assertEqual(json.loads(inspected.stdout)["delimiter"], name)
                selection = {"comma": ["--csv", "exports/data.csv"],
                             "semicolon": ["--csv-directory", "exports"]}.get(name, ["--csv-glob", "exports/*.csv"])
                created = self.cli("init", project, *selection, "--delimiter", "auto",
                                   "--group-by", "region", "--sum-column", "amount", "--language", "en")
                self.assertEqual(created.returncode, 0, created.stderr)
                workflow = json.loads((project / "workflow.json").read_text())
                argv = workflow["tasks"]["summarize"]["argv"]
                if name != "comma":
                    self.assertIn(name, argv)
                self.assertNotIn("auto", argv)
                run = self.cli("run", project / "workflow.json", "report", "--json")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("| North | 1 | 2 |", (project / "build/report.md").read_text())

    def test_auto_rejects_ambiguous_and_mixed_files_without_writing(self):
        ambiguous = self.root / "ambiguous.csv"
        ambiguous.write_text("a,b;c\n1,2;3\n", encoding="utf-8")
        result = self.cli("csv", "inspect", ambiguous, "--delimiter", "auto")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unique CSV separator", result.stderr)
        project = self.root / "project"
        self.write_csv(project / "exports/a.csv", ";", [["region", "amount"], ["North", "2"]])
        self.write_csv(project / "exports/b.csv", ",", [["region", "amount"], ["South", "3"]])
        for selection in (["--csv-directory", "exports"], ["--csv-glob", "exports/*.csv"]):
            result = self.cli("init", project, *selection, "--delimiter", "auto", "--group-by", "region",
                              "--language", "en")
            self.assertEqual(result.returncode, 2)
            self.assertIn("different separators", result.stderr)
            self.assertFalse((project / "workflow.json").exists())


if __name__ == "__main__":
    unittest.main()
