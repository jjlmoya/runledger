import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runledger import workflow_edit
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow


class TaskRenameTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "workflow.json"
        script = self.root / "tasks.py"
        script.write_text(
            "from pathlib import Path\n"
            "import sys\n"
            "Path(sys.argv[1]).write_text('data')\n", encoding="utf-8")
        self.path.write_text(json.dumps({"tasks": {
            "collect": {"argv": ["{python}", "tasks.py", "raw.txt"], "inputs": ["tasks.py"], "outputs": ["raw.txt"]},
            "report": {"argv": ["{python}", "tasks.py", "report.txt"], "inputs": ["raw.txt"],
                       "outputs": ["report.txt"], "depends_on": ["collect"]},
            "publish": {"argv": ["{python}", "tasks.py", "publish.txt"], "depends_on": ["report", "collect"]},
        }}), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "task", "rename", str(self.path), *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_preview_and_rename_update_references_and_execute(self):
        before = self.path.read_bytes()
        preview = self.cli("collect", "extract", "--dry-run", "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout)["updated_dependents"], ["report", "publish"])
        self.assertTrue(json.loads(preview.stdout)["dry_run"])
        self.assertEqual(self.path.read_bytes(), before)
        self.path.chmod(0o600)
        result = self.cli("collect", "extract", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)["dry_run"])
        workflow = load_workflow(self.path)
        self.assertEqual(list(workflow.tasks), ["extract", "report", "publish"])
        self.assertEqual(workflow.tasks["report"].depends_on, ("extract",))
        self.assertEqual(workflow.tasks["publish"].depends_on, ("report", "extract"))
        self.assertTrue(all(task["status"] == "succeeded" for task in run_workflow(workflow)["tasks"]))
        self.assertEqual((self.root / "publish.txt").read_text(encoding="utf-8"), "data")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_invalid_names_and_collisions_preserve_workflow(self):
        before = self.path.read_bytes()
        for old, new in (("missing", "new"), ("collect", "report"), ("collect", "collect"),
                         ("collect", "bad name"), ("collect", "")):
            for preview in (False, True):
                with self.subTest(old=old, new=new, preview=preview), self.assertRaises(WorkflowError):
                    workflow_edit.rename_task(self.path, old, new, dry_run=preview)
                self.assertEqual(self.path.read_bytes(), before)

    def test_read_only_preview_and_concurrent_edit(self):
        self.path.chmod(0o444)
        try:
            self.assertTrue(workflow_edit.rename_task(self.path, "collect", "extract", dry_run=True)["dry_run"])
            with self.assertRaises(WorkflowError):
                workflow_edit.rename_task(self.path, "collect", "extract")
        finally:
            self.path.chmod(0o600)
        before = self.path.read_bytes()
        parse = workflow_edit.parse_workflow

        def change_during_validation(*args):
            result = parse(*args)
            self.path.write_bytes(before + b" \n")
            return result

        with patch.object(workflow_edit, "parse_workflow", side_effect=change_during_validation):
            with self.assertRaises(WorkflowError):
                workflow_edit.rename_task(self.path, "collect", "extract")
        self.assertEqual(self.path.read_bytes(), before + b" \n")
        self.assertFalse(list(self.root.glob(".workflow.json.*.tmp")))

    def test_linked_workflow_is_rejected(self):
        link = self.root / "linked.json"
        try:
            os.link(self.path, link)
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        with self.assertRaises(WorkflowError):
            workflow_edit.rename_task(link, "collect", "extract")


if __name__ == "__main__":
    unittest.main()
