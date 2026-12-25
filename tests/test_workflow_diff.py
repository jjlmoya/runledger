import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.model import WorkflowError, load_workflow
from runledger.report import render_workflow_diff
from runledger.workflow_diff import compare_workflows, workflow_from_git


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

    def test_compare_with_git_revision_without_changing_worktree(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, check=True).stdout
        git("init")
        nested = self.root / "nested"
        nested.mkdir()
        path = nested / "flow.json"
        task = {"argv": [sys.executable, "-c", "pass"]}
        path.write_text(json.dumps({"tasks": {"build": task}}))
        git("add", "nested/flow.json")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "baseline")
        path.write_text(json.dumps({"tasks": {"build": task, "report": {**task, "depends_on": ["build"]}}}))
        original = path.read_bytes()
        baseline = workflow_from_git(path, "HEAD")
        result = compare_workflows(baseline, load_workflow(path))
        self.assertEqual(result["tasks"], [{"name": "report", "change": "added", "fields": []}])
        cli = subprocess.run([sys.executable, "-m", "runledger", "workflow-diff", "--base", "HEAD", str(path),
                              "--json", "--check"], capture_output=True)
        self.assertEqual(cli.returncode, 1, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((nested / ".runledger").exists())
        for ref in ("--invalid", "missing-branch"):
            with self.assertRaises(WorkflowError):
                workflow_from_git(path, ref)
        with self.assertRaises(WorkflowError):
            workflow_from_git(nested / "missing.json", "HEAD")


if __name__ == "__main__":
    unittest.main()
