import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.model import load_workflow
from runledger.report import render_workflow_diff
from runledger.workflow_diff import compare_workflows


class WorkflowDiffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, name, tasks):
        path = self.root / name
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return path

    def test_changes_propagate_in_both_graphs_without_values(self):
        command = [sys.executable, "-c", "pass"]
        before = self.write("before.json", {
            "build": {"argv": command, "env": {"TOKEN": "secret-before"}},
            "report": {"argv": command, "depends_on": ["build"]},
            "old": {"argv": command, "depends_on": ["report"]},
            "other": {"argv": command},
        })
        after = self.write("after.json", {
            "build": {"argv": [*command, "secret-argument"], "env": {"TOKEN": "secret-after"}},
            "report": {"argv": command, "depends_on": ["build"]},
            "new": {"argv": command, "depends_on": ["report"]},
            "other": {"argv": command},
        })
        result = compare_workflows(load_workflow(before), load_workflow(after))
        self.assertEqual(result["tasks"], [
            {"name": "build", "change": "changed", "fields": ["argv", "env"]},
            {"name": "new", "change": "added", "fields": []},
            {"name": "old", "change": "removed", "fields": []},
        ])
        self.assertEqual(result["affected_before"], ["build", "report", "old"])
        self.assertEqual(result["affected_after"], ["build", "report", "new"])
        self.assertNotIn("secret-", json.dumps(result))
        markdown = render_workflow_diff(result, language="en")
        self.assertIn("# Runledger workflow definition comparison", markdown)
        self.assertIn("Affected after", markdown)
        self.assertNotIn("secret-", markdown)
        cli = subprocess.run([sys.executable, "-m", "runledger", "workflow-diff", str(before), str(after), "--json"],
                             capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), result)
        checked = subprocess.run([sys.executable, "-m", "runledger", "workflow-diff", str(before), str(after),
                                  "--check", "--markdown", "--language", "en"], capture_output=True)
        self.assertEqual(checked.returncode, 1)
        self.assertEqual(checked.stdout.decode("utf-8"), markdown)
        self.assertFalse((self.root / ".runledger").exists())

    def test_formatting_changes_do_not_affect_tasks(self):
        path = self.write("flow.json", {"build": {"argv": [sys.executable, "-c", "pass"]}})
        first = load_workflow(path)
        path.write_text(path.read_text() + "\n")
        result = compare_workflows(first, load_workflow(path))
        self.assertNotEqual(result["before_sha256"], result["after_sha256"])
        self.assertEqual(result["tasks"], [])
        self.assertEqual(result["affected_after"], [])
        self.assertFalse(result["changed"])
        checked = subprocess.run([sys.executable, "-m", "runledger", "workflow-diff", str(path), str(path), "--check"],
                                 capture_output=True)
        self.assertEqual(checked.returncode, 0)

    def test_reordering_independent_tasks_is_visible(self):
        task = {"argv": [sys.executable, "-c", "pass"]}
        first = self.write("before.json", {"a": task, "b": task})
        second = self.write("after.json", {"b": task, "a": task})
        result = compare_workflows(load_workflow(first), load_workflow(second))
        self.assertEqual(result["tasks"], [])
        self.assertTrue(result["plan_changed"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["plan_before"], ["a", "b"])
        self.assertEqual(result["plan_after"], ["b", "a"])


if __name__ == "__main__":
    unittest.main()
