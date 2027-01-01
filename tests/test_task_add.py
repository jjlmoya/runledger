import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.scaffold import initialize_script_project
from runledger import workflow_edit


class TaskAddTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "collect.py").write_text("from pathlib import Path\nPath('raw.txt').write_text('data')\n", encoding="utf-8")
        (self.root / "report.py").write_text(
            "from pathlib import Path\nPath('report.txt').write_text(Path('raw.txt').read_text())\n", encoding="utf-8")
        initialize_script_project(self.root, "collect.py", outputs=["raw.txt"])
        self.workflow = self.root / "pipeline.json"
        (self.root / "workflow.json").rename(self.workflow)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "task", "add", *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")

    def test_adds_dependent_script_and_reuses_both_tasks(self):
        result = self.cli(self.workflow, "report", "--script", "report.py", "--input", "raw.txt",
                          "--output", "report.txt", "--depends-on", "run", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["task"], "report")
        workflow = load_workflow(self.workflow)
        self.assertEqual(workflow.tasks["report"].depends_on, ("run",))
        self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["succeeded", "succeeded"])
        self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["cached", "cached"])
        self.assertEqual((self.root / "report.txt").read_text(encoding="utf-8"), "data")

    def test_invalid_additions_leave_original_unchanged(self):
        original = self.workflow.read_bytes()
        for name, options in (("run", {}), ("report", {"inputs": ["raw.txt"]}),
                              ("report", {"outputs": ["raw.txt"]}),
                              ("report", {"depends_on": ["missing"]}),
                              ("report", {"outputs": ["pipeline.json"]}),
                              ("bad name", {})):
            with self.subTest(name=name, options=options), self.assertRaises(WorkflowError):
                workflow_edit.add_script_task(self.workflow, name, "report.py", **options)
            self.assertEqual(self.workflow.read_bytes(), original)

    def test_adds_globs_exclusions_and_environment(self):
        result = self.cli(self.workflow, "report", "--script", "report.py", "--input", "raw.txt",
                          "--input-glob", "data/**/*.csv", "--exclude-glob", "data/drafts/**",
                          "--pass-env", "REPORT_MODE", "--output", "report.txt", "--depends-on", "run")
        self.assertEqual(result.returncode, 0, result.stderr)
        task = load_workflow(self.workflow).tasks["report"]
        self.assertEqual(task.input_globs, ("data/**/*.csv",))
        self.assertEqual(task.input_excludes, ("data/drafts/**",))
        self.assertEqual(task.pass_env, ("REPORT_MODE",))

    def test_concurrent_edit_is_preserved(self):
        original_task = workflow_edit.script_task
        def edit_during_add(*args, **kwargs):
            task = original_task(*args, **kwargs)
            with self.workflow.open("a", encoding="utf-8") as stream:
                stream.write(" \n")
            return task

        before = self.workflow.read_text(encoding="utf-8")
        with patch.object(workflow_edit, "script_task", side_effect=edit_during_add):
            with self.assertRaisesRegex(WorkflowError, "cambió"):
                workflow_edit.add_script_task(self.workflow, "report", "report.py")
        self.assertEqual(self.workflow.read_text(encoding="utf-8"), before + " \n")
        self.assertFalse(list(self.root.glob(".pipeline.json.*.tmp")))

    def test_cli_reports_validation_errors_in_english(self):
        result = self.cli(self.workflow, "report", "--script", "report.py", "--input", "raw.txt")
        self.assertEqual(result.returncode, 2)
        self.assertIn("must depend on run", result.stderr)
        self.assertNotIn("report", load_workflow(self.workflow).tasks)

    def test_preview_matches_saved_script_and_does_not_write_read_only_workflow(self):
        original = self.workflow.read_bytes()
        options = ("report", "--script", "report.py", "--input", "raw.txt", "--output", "report.txt",
                   "--depends-on", "run")
        self.workflow.chmod(0o444)
        try:
            result = self.cli(self.workflow, *options, "--dry-run", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            preview = json.loads(result.stdout)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["task"], "report")
            self.assertEqual(self.workflow.read_bytes(), original)
            self.assertFalse((self.root / "report.txt").exists())
        finally:
            self.workflow.chmod(0o600)
        result = self.cli(self.workflow, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.workflow.read_text(encoding="utf-8"))["tasks"]["report"], preview["definition"])

    def test_preview_validates_dependencies_and_supports_modules(self):
        original = self.workflow.read_bytes()
        invalid = self.cli(self.workflow, "report", "--script", "report.py", "--depends-on", "missing", "--dry-run", "--json")
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("missing", invalid.stderr)
        result = self.cli(self.workflow, "report", "--module", "report", "--dry-run", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["definition"]["argv"], ["{python}", "-m", "report"])
        self.assertEqual(self.workflow.read_bytes(), original)

    def test_preview_still_rejects_linked_workflow(self):
        link = self.root / "linked.json"
        try:
            os.link(self.workflow, link)
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        with self.assertRaisesRegex(WorkflowError, "sin enlaces"):
            workflow_edit.add_script_task(link, "report", "report.py", dry_run=True)

    def test_refuses_linked_workflow_files(self):
        link = self.root / "linked.json"
        try:
            os.link(self.workflow, link)
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        with self.assertRaisesRegex(WorkflowError, "sin enlaces"):
            workflow_edit.add_script_task(link, "report", "report.py")
        self.assertNotIn("report", load_workflow(self.workflow).tasks)

    def test_preserves_permissions_and_refuses_read_only_files(self):
        self.workflow.chmod(0o600)
        workflow_edit.add_script_task(self.workflow, "report", "report.py")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.workflow.stat().st_mode), 0o600)
        self.workflow.chmod(0o444)
        try:
            with self.assertRaisesRegex(WorkflowError, "solo lectura"):
                workflow_edit.add_script_task(self.workflow, "another", "report.py")
        finally:
            self.workflow.chmod(0o600)


if __name__ == "__main__":
    unittest.main()
