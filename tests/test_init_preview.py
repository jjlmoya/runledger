import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from link_support import symlink


ROOT = Path(__file__).resolve().parents[1]


class InitPreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=ROOT,
                              capture_output=True, encoding="utf-8", timeout=30)

    def preview_and_create(self, project, options):
        before = {p.relative_to(project) for p in project.rglob("*")} if project.exists() else None
        preview = self.cli("init", project, *options, "--dry-run", "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        plan = json.loads(preview.stdout)
        self.assertTrue(plan["dry_run"])
        after = {p.relative_to(project) for p in project.rglob("*")} if project.exists() else None
        self.assertEqual(before, after)
        created = self.cli("init", project, *options, "--json")
        self.assertEqual(created.returncode, 0, created.stderr)
        actual = json.loads(created.stdout)
        self.assertEqual(plan["files"], actual["files"])
        self.assertEqual(plan["preserved"], actual["preserved"])
        self.assertEqual(plan["workflow"], json.loads((project / "workflow.json").read_text(encoding="utf-8")))

    def test_templates_preview_without_creating_parent_directories(self):
        for template in ("sales", "inventory", "failure-recovery"):
            with self.subTest(template=template):
                self.preview_and_create(self.root / "new" / template, ["--template", template])

    def test_script_and_csv_modes_match_actual_workflow(self):
        options = {
            "script": ["--script", "report.py", "--output", "out.txt", "--pass-env", "TOKEN"],
            "module": ["--module", "pkg.report", "--output", "out.txt"],
            "csv": ["--csv", "data/one.csv", "--group-by", "region", "--sum-column", "amount", "--delimiter", "semicolon"],
            "directory": ["--csv-directory", "data", "--group-by", "region", "--delimiter", "semicolon"],
            "glob": ["--csv-glob", "data/**/*.csv", "--group-by", "region", "--delimiter", "semicolon"],
        }
        for mode, args in options.items():
            with self.subTest(mode=mode):
                project = self.root / mode
                (project / "data").mkdir(parents=True)
                (project / "data/one.csv").write_text("region;amount\nNorth;2\n", encoding="utf-8")
                (project / "report.py").write_text("raise RuntimeError('must not execute')\n", encoding="utf-8")
                (project / "pkg").mkdir()
                (project / "pkg/report.py").write_text("raise RuntimeError('must not execute')\n", encoding="utf-8")
                (project / "README.md").write_text("keep", encoding="utf-8")
                self.preview_and_create(project, args)
                self.assertEqual((project / "README.md").read_text(encoding="utf-8"), "keep")

    def test_conflicts_and_invalid_inputs_fail_without_writes(self):
        project = self.root / "project"
        project.mkdir()
        (project / "workflow.json").write_text("original", encoding="utf-8")
        for options in ([], ["--script", "missing.py"], ["--csv", "missing.csv", "--group-by", "x"]):
            result = self.cli("init", project, *options, "--dry-run", "--json")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(list(project.iterdir()), [project / "workflow.json"])
            self.assertEqual((project / "workflow.json").read_text(encoding="utf-8"), "original")
        blocked = self.root / "file"
        blocked.write_text("x", encoding="utf-8")
        self.assertEqual(self.cli("init", blocked / "child", "--dry-run").returncode, 2)

    def test_linked_template_parent_is_rejected(self):
        project = self.root / "project"
        project.mkdir()
        external = self.root / "external"
        external.mkdir()
        symlink(project / "receipts", external, target_is_directory=True)
        result = self.cli("init", project, "--template", "inventory", "--dry-run")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(list(external.iterdir()), [])
        self.assertFalse((project / "workflow.json").exists())

    def test_human_preview_explains_no_write(self):
        result = self.cli("init", self.root / "new", "--dry-run", "--language", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No files written", result.stdout)
        self.assertIn('"tasks"', result.stdout)
        self.assertFalse((self.root / "new").exists())


if __name__ == "__main__":
    unittest.main()
