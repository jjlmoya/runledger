import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.scaffold import initialize_script_project


class ScriptInitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "scripts").mkdir()
        (self.root / "scripts/report.py").write_text(
            "import argparse\nfrom pathlib import Path\n"
            "p = argparse.ArgumentParser()\np.add_argument('--prefix')\na = p.parse_args()\n"
            "Path('report.txt').write_text(a.prefix + Path('data.txt').read_text())\n", encoding="utf-8")
        (self.root / "data.txt").write_text("one", encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")

    def test_existing_script_runs_and_cache_tracks_inputs(self):
        result = self.cli("init", self.root, "--script", "scripts/report.py", "--input", "data.txt",
                          "--output", "report.txt", "--arg=--prefix", "--arg=Result: ", "--language", "en", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["files"], ["workflow.json"])
        self.assertFalse((self.root / "report.txt").exists())
        self.assertFalse((self.root / "README.md").exists())
        workflow = load_workflow(self.root / "workflow.json")
        self.assertEqual(workflow.tasks["run"].inputs, ("scripts/report.py", "data.txt"))
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "report.txt").read_text(), "Result: one")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        (self.root / "data.txt").write_text("two", encoding="utf-8")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "report.txt").read_text(), "Result: two")
        script = self.root / "scripts/report.py"
        with script.open("a", encoding="utf-8") as stream:
            stream.write("# changed script\n")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")

    def test_without_outputs_disables_cache(self):
        initialize_script_project(self.root, "scripts/report.py")
        workflow = load_workflow(self.root / "workflow.json")
        self.assertFalse(workflow.tasks["run"].cache)

    def test_globs_exclusions_and_environment_control_cache(self):
        (self.root / "receipts/drafts").mkdir(parents=True)
        (self.root / "receipts/one.csv").write_text("one", encoding="utf-8")
        (self.root / "receipts/drafts/skip.csv").write_text("draft", encoding="utf-8")
        (self.root / "scripts/report.py").write_text(
            "import os\nfrom pathlib import Path\n"
            "files = sorted(Path('receipts').glob('*.csv'))\n"
            "Path('report.txt').write_text(os.environ['REPORT_MODE'] + ':' + ','.join(p.read_text() for p in files))\n",
            encoding="utf-8")
        result = self.cli("init", self.root, "--script", "scripts/report.py", "--input-glob", "receipts/**/*.csv",
                          "--exclude-glob", "receipts/drafts/**", "--pass-env", "REPORT_MODE", "--output", "report.txt", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        workflow = load_workflow(self.root / "workflow.json")
        self.assertEqual(workflow.tasks["run"].pass_env, ("REPORT_MODE",))
        with patch.dict(os.environ, {"REPORT_MODE": "private-value"}):
            status = lambda: run_workflow(workflow)["tasks"][0]["status"]
            self.assertEqual(status(), "succeeded")
            self.assertEqual(status(), "cached")
            (self.root / "receipts/drafts/skip.csv").write_text("changed", encoding="utf-8")
            self.assertEqual(status(), "cached")
            (self.root / "receipts/two.csv").write_text("two", encoding="utf-8")
            self.assertEqual(status(), "succeeded")
            self.assertEqual((self.root / "report.txt").read_text(encoding="utf-8"), "private-value:one,two")
            os.environ["REPORT_MODE"] = "new-value"
            self.assertEqual(status(), "succeeded")
            self.assertEqual((self.root / "report.txt").read_text(encoding="utf-8"), "new-value:one,two")
        self.assertNotIn("private-value", (self.root / "workflow.json").read_text(encoding="utf-8"))

    def test_invalid_script_options_do_not_create_workflow(self):
        for options in (("--exclude-glob", "drafts/**"), ("--input-glob", "../*.csv"),
                        ("--pass-env", "INVALID-NAME")):
            with self.subTest(options=options):
                result = self.cli("init", self.root, "--script", "scripts/report.py", *options)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.root / "workflow.json").exists())
        for option in ("--input-glob", "--exclude-glob", "--pass-env"):
            result = self.cli("init", self.root, option, "VALUE", "--language", "en")
            self.assertEqual(result.returncode, 2)
            self.assertIn("require --script", result.stderr)

    def test_rejects_unsafe_paths_overlap_and_existing_workflow(self):
        for options in ({"script": "../report.py"}, {"script": "missing.py"},
                        {"script": "scripts/report.py", "outputs": ["../outside"]},
                        {"script": "scripts/report.py", "outputs": ["scripts/report.py"]},
                        {"script": "scripts/report.py", "outputs": ["workflow.json"]}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                initialize_script_project(self.root, **options)
            self.assertFalse((self.root / "workflow.json").exists())
        existing = self.root / "workflow.json"
        existing.write_text("keep", encoding="utf-8")
        with self.assertRaises(WorkflowError):
            initialize_script_project(self.root, "scripts/report.py")
        self.assertEqual(existing.read_text(), "keep")

    def test_cli_rejects_conflicting_options_and_explains_missing_script(self):
        result = self.cli("init", self.root, "--input", "data.txt", "--language", "en")
        self.assertEqual(result.returncode, 2)
        self.assertIn("require --script", result.stderr)
        result = self.cli("init", self.root, "--script", "missing.py", "--language", "en")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Python script not found", result.stderr)
        result = self.cli("init", self.root, "--script", "scripts/report.py", "--template", "sales")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "workflow.json").exists())


if __name__ == "__main__":
    unittest.main()
