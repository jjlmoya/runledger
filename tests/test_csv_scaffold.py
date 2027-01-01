import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from link_support import symlink
from runledger.model import WorkflowError, load_workflow
from runledger.scaffold import initialize_csv_directory, initialize_csv_globs, initialize_csv_project


ROOT = Path(__file__).resolve().parents[1]


class CsvScaffoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "data").mkdir()
        self.csv = self.root / "data" / "sales.csv"
        self.csv.write_text('region,amount\nNorth,0.1\nNorth,0.2\n"South|West",2\n', encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=ROOT,
                              capture_output=True, encoding="utf-8", timeout=30)

    def run_report(self):
        result = self.cli("run", self.root / "workflow.json", "report", "--json")
        return result.returncode, json.loads(result.stdout)

    def test_existing_csv_generates_portable_cached_report(self):
        original = self.csv.read_bytes()
        created = self.cli("init", self.root, "--csv", "data/sales.csv", "--group-by", "region",
                           "--sum-column", "amount", "--json")
        self.assertEqual(created.returncode, 0, created.stderr)
        self.assertIn("csv_report.py", json.loads(created.stdout)["files"])
        self.assertEqual(self.csv.read_bytes(), original)
        self.assertEqual(load_workflow(self.root / "workflow.json").tasks["report"].depends_on, ("summarize",))
        code, first = self.run_report()
        self.assertEqual(code, 0, first)
        self.assertEqual([t["status"] for t in first["tasks"]], ["succeeded", "succeeded"])
        _, second = self.run_report()
        self.assertEqual([t["status"] for t in second["tasks"]], ["cached", "cached"])
        report = (self.root / "build/report.md").read_text(encoding="utf-8")
        self.assertIn("| North | 2 | 0.3 |", report)
        self.assertIn(r"South\|West", report)
        self.csv.write_text("region,amount\nNorth,4\n", encoding="utf-8")
        _, third = self.run_report()
        self.assertEqual([t["status"] for t in third["tasks"]], ["succeeded", "succeeded"])
        self.assertIn("| North | 1 | 4 |", (self.root / "build/report.md").read_text(encoding="utf-8"))

    def test_count_only_and_unicode_columns(self):
        self.csv.write_text("ciudad,valor\nMálaga,1\nMálaga,2\n", encoding="utf-8-sig")
        initialize_csv_project(self.root, "data/sales.csv", group_by="ciudad")
        code, result = self.run_report()
        self.assertEqual(code, 0, result)
        self.assertIn("| Málaga | 2 |", (self.root / "build/report.md").read_text(encoding="utf-8"))

    def test_invalid_options_and_paths_leave_project_untouched(self):
        for path, group, summed in (("../outside.csv", "region", None), ("missing.csv", "region", None),
                                    ("data/sales.csv", None, None), ("data/sales.csv", "missing", None),
                                    ("data/sales.csv", "region", "missing"), ("data/sales.csv", "region", "region")):
            with self.subTest(path=path, group=group, summed=summed), self.assertRaises(WorkflowError):
                initialize_csv_project(self.root, path, group_by=group, sum_column=summed)
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertFalse((self.root / "csv_report.py").exists())
        self.assertEqual(self.cli("init", self.root, "--group-by", "region").returncode, 2)
        self.assertEqual(self.cli("init", self.root, "--csv", "data/sales.csv", "--script", "x.py").returncode, 2)

    def test_conflicts_and_invalid_data(self):
        script = self.root / "csv_report.py"
        script.write_text("keep", encoding="utf-8")
        with self.assertRaises(WorkflowError):
            initialize_csv_project(self.root, "data/sales.csv", group_by="region")
        self.assertEqual(script.read_text(encoding="utf-8"), "keep")
        self.assertFalse((self.root / "workflow.json").exists())
        script.unlink()
        initialize_csv_project(self.root, "data/sales.csv", group_by="region", sum_column="amount")
        for data in ("region,amount\nNorth,NaN\n", "region,amount\nNorth,nope\n",
                     "region,amount\nNorth\n", "region,amount\nNorth,1,extra\n"):
            with self.subTest(data=data):
                self.csv.write_text(data, encoding="utf-8")
                code, result = self.run_report()
                self.assertEqual(code, 1)
                self.assertEqual(result["tasks"][0]["status"], "failed")
                self.assertFalse((self.root / "build/report.md").exists())

    def test_duplicate_headers_are_rejected(self):
        self.csv.write_text("region,region\nNorth,South\n", encoding="utf-8")
        with self.assertRaises(WorkflowError):
            initialize_csv_project(self.root, "data/sales.csv", group_by="region")
        self.assertFalse((self.root / "workflow.json").exists())

    def test_csv_cannot_be_a_generated_output(self):
        (self.root / "build").mkdir()
        for name in ("summary.json", "report.md"):
            (self.root / "build" / name).write_text("region,amount\nNorth,1\n", encoding="utf-8")
            with self.subTest(name=name), self.assertRaises(WorkflowError):
                initialize_csv_project(self.root, f"build/{name}", group_by="region")
        self.assertFalse((self.root / "workflow.json").exists())

    def test_directory_tracks_added_removed_and_nested_files(self):
        created = self.cli("init", self.root, "--csv-directory", "data", "--group-by", "region",
                           "--sum-column", "amount", "--json")
        self.assertEqual(created.returncode, 0, created.stderr)
        task = load_workflow(self.root / "workflow.json").tasks["summarize"]
        self.assertEqual(task.input_globs, ("data/*.csv",))
        self.assertTrue(task.require_input_globs)
        _, first = self.run_report()
        self.assertEqual([t["status"] for t in first["tasks"]], ["succeeded", "succeeded"])
        _, second = self.run_report()
        self.assertEqual([t["status"] for t in second["tasks"]], ["cached", "cached"])
        (self.root / "data/drafts").mkdir()
        (self.root / "data/drafts/ignored.csv").write_text("wrong\n", encoding="utf-8")
        _, nested = self.run_report()
        self.assertEqual([t["status"] for t in nested["tasks"]], ["cached", "cached"])
        added = self.root / "data/new.csv"
        added.write_text("region,amount\nNorth,1.7\n", encoding="utf-8")
        _, rebuilt = self.run_report()
        self.assertEqual([t["status"] for t in rebuilt["tasks"]], ["succeeded", "succeeded"])
        report = self.root / "build/report.md"
        self.assertIn("| North | 3 | 2.0 |", report.read_text(encoding="utf-8"))
        added.unlink()
        _, removed = self.run_report()
        self.assertEqual([t["status"] for t in removed["tasks"]], ["succeeded", "succeeded"])
        self.assertIn("| North | 2 | 0.3 |", report.read_text(encoding="utf-8"))
        added.write_text("other,amount\nNorth,1\n", encoding="utf-8")
        code, invalid = self.run_report()
        self.assertEqual(code, 1)
        self.assertEqual(invalid["tasks"][0]["status"], "failed")

    def test_directory_validates_all_headers_and_paths_before_writing(self):
        (self.root / "data/other.csv").write_text("other,amount\nNorth,1\n", encoding="utf-8")
        for directory in ("data", "missing", "../data", "data/*", ".git"):
            with self.subTest(directory=directory), self.assertRaises(WorkflowError):
                initialize_csv_directory(self.root, directory, group_by="region", sum_column="amount")
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertFalse((self.root / "csv_report.py").exists())

    def test_directory_root_and_count_only(self):
        source = self.root / "root.csv"
        source.write_text("region,amount\nWest,1\n", encoding="utf-8")
        initialize_csv_directory(self.root, ".", group_by="region")
        self.assertEqual(load_workflow(self.root / "workflow.json").tasks["summarize"].input_globs, ("*.csv",))
        code, result = self.run_report()
        self.assertEqual(code, 0, result)
        self.assertIn("| West | 1 |", (self.root / "build/report.md").read_text(encoding="utf-8"))
        source.unlink()
        self.assertNotEqual(self.cli("run", self.root / "workflow.json", "report", "--json").returncode, 0)

    def test_directory_rejects_link_to_output_or_outside_project(self):
        (self.root / "build").mkdir()
        output = self.root / "build/report.md"
        output.write_text("region,amount\nNorth,1\n", encoding="utf-8")
        link = self.root / "data/link.csv"
        symlink(link, output)
        with self.assertRaises(WorkflowError):
            initialize_csv_directory(self.root, "data", group_by="region")
        link.unlink()
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / "outside.csv"
            target.write_text("region,amount\nNorth,1\n", encoding="utf-8")
            symlink(link, target)
            with self.assertRaises(WorkflowError):
                initialize_csv_directory(self.root, "data", group_by="region")
        self.assertFalse((self.root / "workflow.json").exists())

    def test_globs_track_nested_exports_and_ignore_exclusions(self):
        (self.root / "data/east").mkdir()
        (self.root / "data/drafts").mkdir()
        (self.root / "data/east/day.csv").write_text("region,amount\nNorth,2\n", encoding="utf-8")
        (self.root / "data/drafts/skip.csv").write_text("invalid\n", encoding="utf-8")
        (self.root / "extra.csv").write_text("region,amount\nWest,3\n", encoding="utf-8")
        created = self.cli("init", self.root, "--csv-glob", "data/**/*.csv", "--csv-glob", "extra.csv",
                           "--exclude-glob", "data/drafts/**", "--group-by", "region",
                           "--sum-column", "amount", "--json")
        self.assertEqual(created.returncode, 0, created.stderr)
        self.assertTrue((self.root / "runledger_patterns.py").is_file())
        task = load_workflow(self.root / "workflow.json").tasks["summarize"]
        self.assertEqual(task.input_globs, ("data/**/*.csv", "extra.csv"))
        self.assertEqual(task.input_excludes, ("data/drafts/**",))
        _, first = self.run_report()
        self.assertEqual([t["status"] for t in first["tasks"]], ["succeeded", "succeeded"])
        _, cached = self.run_report()
        self.assertEqual([t["status"] for t in cached["tasks"]], ["cached", "cached"])
        (self.root / "data/drafts/skip.csv").write_text("changed\n", encoding="utf-8")
        _, ignored = self.run_report()
        self.assertEqual([t["status"] for t in ignored["tasks"]], ["cached", "cached"])
        (self.root / "data/east/new.csv").write_text("region,amount\nNorth,4\n", encoding="utf-8")
        _, changed = self.run_report()
        self.assertEqual([t["status"] for t in changed["tasks"]], ["succeeded", "succeeded"])
        self.assertIn("| North | 4 | 6.3 |", (self.root / "build/report.md").read_text(encoding="utf-8"))
        (self.root / "extra.csv").unlink()
        self.assertNotEqual(self.cli("run", self.root / "workflow.json", "report", "--json").returncode, 0)

    def test_globs_reject_invalid_or_unmatched_patterns_without_writing(self):
        for patterns, excludes in ((["../*.csv"], []), (["data/*.txt"], []), (["missing/*.csv"], []),
                                   (["data/*.csv"], ["../**"]), (["data/*.csv"], ["data/**"])):
            with self.subTest(patterns=patterns, excludes=excludes), self.assertRaises(WorkflowError):
                initialize_csv_globs(self.root, patterns, excludes, group_by="region")
        self.assertFalse((self.root / "workflow.json").exists())
        self.assertFalse((self.root / "runledger_patterns.py").exists())

    def test_globs_preserve_existing_pattern_helper(self):
        helper = self.root / "runledger_patterns.py"
        helper.write_text("keep", encoding="utf-8")
        with self.assertRaises(WorkflowError):
            initialize_csv_globs(self.root, ["data/*.csv"], [], group_by="region")
        self.assertEqual(helper.read_text(encoding="utf-8"), "keep")
        self.assertFalse((self.root / "workflow.json").exists())


if __name__ == "__main__":
    unittest.main()
