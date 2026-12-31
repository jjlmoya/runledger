import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runledger.model import WorkflowError, load_workflow
from runledger import workflow_edit


class TaskRemoveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "workflow.json"
        self.path.write_text(json.dumps({"tasks": {
            "source": {"argv": [sys.executable, "-c", "pass"], "outputs": ["source.txt"]},
            "report": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["source"], "inputs": ["source.txt"]},
            "publish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["report"]},
            "other": {"argv": [sys.executable, "-c", "pass"]},
        }}), encoding="utf-8")
        (self.root / "source.txt").write_text("keep", encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "task", "remove", str(self.path), *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_preview_and_cascade_remove_only_definitions(self):
        original = self.path.read_bytes()
        refused = self.cli("source")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("report", refused.stderr)
        self.assertEqual(self.path.read_bytes(), original)
        preview = self.cli("source", "--cascade", "--dry-run", "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout)["tasks"], ["publish", "report", "source"])
        self.assertTrue(json.loads(preview.stdout)["dry_run"])
        self.assertEqual(self.path.read_bytes(), original)
        if os.name != "nt":
            self.path.chmod(0o600)
        removed = self.cli("source", "--cascade", "--json")
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertFalse(json.loads(removed.stdout)["dry_run"])
        self.assertEqual(list(load_workflow(self.path).tasks), ["other"])
        self.assertEqual((self.root / "source.txt").read_text(encoding="utf-8"), "keep")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_unknown_last_task_and_read_only_preview(self):
        original = self.path.read_bytes()
        self.assertEqual(self.cli("missing").returncode, 2)
        self.path.chmod(0o444)
        try:
            self.assertEqual(self.cli("publish", "--dry-run").returncode, 0)
            self.assertEqual(self.cli("publish").returncode, 2)
        finally:
            self.path.chmod(0o600)
        self.assertEqual(self.path.read_bytes(), original)
        self.path.write_text(json.dumps({"tasks": {"only": {"argv": [sys.executable, "-c", "pass"]}}}), encoding="utf-8")
        self.assertEqual(self.cli("only", "--cascade").returncode, 2)
        self.assertIn("only", load_workflow(self.path).tasks)

    def test_concurrent_edit_is_preserved(self):
        parse = workflow_edit.parse_workflow
        calls = 0

        def edit_during_validation(*args):
            nonlocal calls
            result = parse(*args)
            calls += 1
            if calls == 2:
                with self.path.open("ab") as stream:
                    stream.write(b" \n")
            return result

        original = self.path.read_bytes()
        with patch.object(workflow_edit, "parse_workflow", side_effect=edit_during_validation):
            with self.assertRaises(WorkflowError):
                workflow_edit.remove_task(self.path, "publish")
        self.assertEqual(self.path.read_bytes(), original + b" \n")
        self.assertFalse(list(self.root.glob(".workflow.json.*.tmp")))

    def test_refuses_linked_workflows(self):
        link = self.root / "link.json"
        try:
            os.link(self.path, link)
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        with self.assertRaises(WorkflowError):
            workflow_edit.remove_task(link, "publish")


if __name__ == "__main__":
    unittest.main()
