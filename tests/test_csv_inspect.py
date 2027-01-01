import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.csv_inspect import inspect_csv


ROOT = Path(__file__).resolve().parents[1]


class CsvInspectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "sales.csv"
        self.path.write_text("region,amount,code,note\nMálaga,0.1,001,\nWest,2,ABC,secret\n",
                             encoding="utf-8-sig")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=ROOT,
                              capture_output=True, encoding="utf-8", timeout=30)

    def test_inspects_without_modifying_or_disclosing_row_values(self):
        original = self.path.read_bytes()
        result = self.cli("csv", "inspect", self.path, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["sampled_rows"], 2)
        self.assertFalse(data["truncated"])
        self.assertEqual([c["observed_type"] for c in data["columns"]],
                         ["text", "numeric", "mixed", "text"])
        self.assertEqual(data["columns"][3]["empty"], 1)
        self.assertNotIn("secret", result.stdout)
        self.assertNotIn("Málaga", result.stdout)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_sample_limit_and_exact_size(self):
        limited = inspect_csv(self.path, rows=1)
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["columns"][2]["observed_type"], "numeric")
        self.assertFalse(inspect_csv(self.path, rows=2)["truncated"])
        for rows in (0, -1, 10001, True):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                inspect_csv(self.path, rows=rows)

    def test_empty_headers_malformed_rows_and_numbers(self):
        for content in ("", "a,a\n1,2\n", "a,\n1,2\n", "a,b\n1\n", 'a,b\n"unterminated,2'):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                result = self.cli("csv", "inspect", self.path)
                self.assertEqual(result.returncode, 2)
                self.assertIn("could not inspect CSV", result.stderr)
        self.path.write_text("n\nNaN\nInfinity\n1e101\n0.25\n", encoding="utf-8")
        column = inspect_csv(self.path)["columns"][0]
        self.assertEqual((column["numeric"], column["text"], column["observed_type"]), (1, 3, "mixed"))

    def test_header_only_and_missing_file(self):
        self.path.write_text("region,amount\n", encoding="utf-8")
        data = inspect_csv(self.path)
        self.assertEqual(data["sampled_rows"], 0)
        self.assertEqual([c["observed_type"] for c in data["columns"]], ["empty", "empty"])
        self.assertEqual(self.cli("csv", "inspect", self.root / "missing.csv").returncode, 2)

    def test_inspected_columns_work_with_initializer(self):
        columns = inspect_csv(self.path)["columns"]
        created = self.cli("init", self.root, "--csv", "sales.csv", "--group-by", columns[0]["name"],
                           "--sum-column", columns[1]["name"], "--language", "en")
        self.assertEqual(created.returncode, 0, created.stderr)
        run = self.cli("run", self.root / "workflow.json", "report")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("0.1", (self.root / "build/report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
