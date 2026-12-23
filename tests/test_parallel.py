import json
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow


class ParallelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def workflow(self, tasks):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": tasks}))
        return load_workflow(manifest)

    def test_independent_tasks_overlap_and_dependencies_wait(self):
        def command(own, other):
            script = (
                "from pathlib import Path; import time; "
                f"Path('{own}').write_text('ok'); "
                f"deadline=time.monotonic()+3; p=Path('{other}'); "
                "exec('while not p.exists() and time.monotonic()<deadline:\\n time.sleep(0.01)'); "
                "assert p.exists()"
            )
            return [sys.executable, "-c", script]
        workflow = self.workflow({
            "a": {"argv": command("a", "b"), "outputs": ["a"]},
            "b": {"argv": command("b", "a"), "outputs": ["b"]},
            "finish": {"argv": [sys.executable, "-c", "from pathlib import Path; assert Path('a').exists() and Path('b').exists()"],
                       "depends_on": ["a", "b"]},
        })
        result = run_workflow(workflow, ["finish"], jobs=2)
        self.assertEqual(result["status"], "succeeded", result)
        self.assertEqual([task["name"] for task in result["tasks"]], ["a", "b", "finish"])

    def test_failure_does_not_start_dependents(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(3)"]},
            "other": {"argv": [sys.executable, "-c", "pass"]},
            "after": {"argv": [sys.executable, "-c", "open('bad', 'w').close()"],
                      "depends_on": ["fail"]},
        })
        result = run_workflow(workflow, jobs=2)
        self.assertEqual(result["status"], "failed")
        self.assertFalse((self.root / "bad").exists())
        self.assertNotIn("after", [task["name"] for task in result["tasks"]])

    def test_parallel_tasks_share_artifacts_safely(self):
        tasks = {
            f"t{i}": {"argv": [sys.executable, "-c", f"open('t{i}.txt', 'w').write('same')"],
                      "outputs": [f"t{i}.txt"], "cache": True}
            for i in range(4)
        }
        workflow = self.workflow(tasks)
        first = run_workflow(workflow, jobs=4)
        self.assertEqual(first["status"], "succeeded", first)
        for i in range(4):
            (self.root / f"t{i}.txt").unlink()
        restored = run_workflow(workflow, jobs=4, restore=True)
        self.assertEqual([task["status"] for task in restored["tasks"]], ["restored"] * 4)

    def test_rejects_invalid_worker_counts(self):
        workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"]}})
        for jobs in (0, -1, True):
            with self.subTest(jobs=jobs), self.assertRaises(WorkflowError):
                run_workflow(workflow, jobs=jobs)


if __name__ == "__main__":
    unittest.main()
