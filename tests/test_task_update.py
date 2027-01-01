"""Tests for updating workflow tasks through the CLI and editing API."""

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


class TaskUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "workflow.json"
        (self.root / "task.py").write_text(
            "from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text('done')\n"
            "if sys.argv[1] == 'report.txt': Path('report.csv').write_text('done')\n",
            encoding="utf-8",
        )
        self.path.write_text(json.dumps({
            "$schema": "./workflow.schema.json",
            "tasks": {
                "collect": {"argv": ["{python}", "task.py", "raw.txt"], "inputs": ["task.py"],
                            "outputs": ["raw.txt"], "python_imports": "task.py"},
                "report": {"argv": ["{python}", "task.py", "report.txt"], "inputs": ["raw.txt"],
                           "outputs": ["report.txt"], "depends_on": ["collect"],
                           "env": {"TOKEN": "private-value"}, "timeout": 20},
                "publish": {"argv": ["{python}", "task.py", "published.txt"], "depends_on": ["report"]},
            },
        }), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "runledger", "task", "update", str(self.path), *args],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )

    def test_preview_then_apply_and_execute(self):
        original = self.path.read_bytes()
        args = ("report", "--add-input", "extra.txt", "--remove-input", "raw.txt",
                "--add-output", "report.csv", "--remove-dependency", "collect",
                "--set", 'timeout=30', "--unset", "env", "--json")
        preview = self.cli(*args, "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        result = json.loads(preview.stdout)
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["changes"]["inputs"]["after"], ["extra.txt"])
        self.assertEqual(result["changes"]["env"]["before"], {"TOKEN": "<redacted>"})
        self.assertNotIn("private-value", preview.stdout)
        self.assertEqual(self.path.read_bytes(), original)
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(self.path.read_bytes())
        self.assertEqual(document["$schema"], "./workflow.schema.json")
        self.assertEqual(document["tasks"]["report"]["timeout"], 30)
        self.assertNotIn("env", document["tasks"]["report"])
        self.assertEqual(document["tasks"]["collect"], json.loads(original)["tasks"]["collect"])
        (self.root / "extra.txt").write_text("input", encoding="utf-8")
        run = run_workflow(load_workflow(self.path))
        self.assertTrue(all(task["status"] == "succeeded" for task in run["tasks"]))
        self.assertTrue((self.root / "published.txt").exists())

    def test_all_invalid_edits_leave_file_untouched(self):
        original = self.path.read_bytes()
        cases = [
            ("missing", "--set", "timeout=1"),
            ("report",),
            ("report", "--set", "timeout=oops"),
            ("report", "--set", "timeout=NaN"),
            ("report", "--set", 'env={"X":"a","X":"b"}'),
            ("report", "--set", 'env={"X":"\\ud800"}'),
            ("report", "--set", "unknown=true"),
            ("report", "--unset", "argv"),
            ("report", "--unset", "cache"),
            ("report", "--set", "timeout=1", "--set", "timeout=2"),
            ("report", "--set", 'inputs=[]', "--add-input", "x"),
            ("report", "--add-input", "raw.txt"),
            ("report", "--remove-input", "missing.txt"),
            ("report", "--add-input", "x", "--remove-input", "x"),
            ("report", "--add-dependency", "publish"),
            ("report", "--add-dependency", "missing"),
            ("report", "--add-output", "../outside"),
            ("collect", "--remove-input", "task.py"),
        ]
        for args in cases:
            for preview in (False, True):
                with self.subTest(args=args, preview=preview):
                    result = self.cli(*args, *(["--dry-run"] if preview else []))
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertEqual(self.path.read_bytes(), original)

    def test_noop_preserves_file_identity_and_mode(self):
        original = self.path.read_bytes()
        identity = self.path.stat()
        result = workflow_edit.update_task(self.path, "report", set_fields=["timeout=20"])
        self.assertEqual(result["changes"], {})
        self.assertTrue(os.path.samestat(identity, self.path.stat()))
        self.assertEqual(self.path.read_bytes(), original)

    def test_equal_python_values_still_validate_json_types(self):
        workflow_edit.update_task(self.path, "report", set_fields=["cache=true"])
        original = self.path.read_bytes()
        for preview in (False, True):
            with self.subTest(preview=preview), self.assertRaises(WorkflowError):
                workflow_edit.update_task(self.path, "report", set_fields=["cache=1"], dry_run=preview)
            self.assertEqual(self.path.read_bytes(), original)

    def test_advanced_fields_and_redaction(self):
        result = workflow_edit.update_task(
            self.path, "report", set_fields=['env={"OTHER":"new-secret"}', 'retries=2',
                                             'retry_codes=[1]', 'resources=["cpu"]'],
            dry_run=True,
        )
        self.assertEqual(result["changes"]["env"]["after"], {"OTHER": "<redacted>"})
        self.assertNotIn("new-secret", json.dumps(result))
        workflow_edit.update_task(self.path, "report", set_fields=['env={"OTHER":"new-secret"}', 'retries=2'])
        self.assertEqual(json.loads(self.path.read_bytes())["tasks"]["report"]["env"], {"OTHER": "new-secret"})

    def test_read_only_and_concurrent_edit(self):
        original = self.path.read_bytes()
        self.path.chmod(0o444)
        try:
            self.assertTrue(workflow_edit.update_task(self.path, "report", set_fields=["timeout=30"], dry_run=True)["dry_run"])
            with self.assertRaises(WorkflowError):
                workflow_edit.update_task(self.path, "report", set_fields=["timeout=30"])
        finally:
            self.path.chmod(0o600)
        parse = workflow_edit.parse_workflow

        def concurrent_edit(*args):
            result = parse(*args)
            self.path.write_bytes(original + b" \n")
            return result

        with patch.object(workflow_edit, "parse_workflow", side_effect=concurrent_edit):
            with self.assertRaises(WorkflowError):
                workflow_edit.update_task(self.path, "report", set_fields=["timeout=30"])
        self.assertEqual(self.path.read_bytes(), original + b" \n")
        self.assertFalse(list(self.root.glob(".workflow.json.*.tmp")))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_help_and_output_languages(self):
        result = self.cli("report", "--set", "timeout=30", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Would update report", result.stdout)
        result = self.cli("report", "--set", "timeout=30", "--language", "es")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Actualizada report", result.stdout)


if __name__ == "__main__":
    unittest.main()
