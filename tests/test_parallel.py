import json
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.audit import audit_state
from runledger.dashboard import public_run
from runledger.model import WorkflowError, load_workflow
from runledger.report import render_report
from runledger.storage import show_run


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

    def test_resources_serialize_shared_tasks_without_blocking_independent_work(self):
        first = ("from pathlib import Path; import time; Path('a_started').touch(); "
                 "deadline=time.monotonic()+8; p=Path('c_started'); "
                 "exec('while not p.exists() and time.monotonic()<deadline:\\n time.sleep(.01)'); "
                 "assert p.exists(); Path('a_done').touch()")
        independent = ("from pathlib import Path; import time; deadline=time.monotonic()+8; "
                       "p=Path('a_started'); exec('while not p.exists() and time.monotonic()<deadline:\\n time.sleep(.01)'); "
                       "assert p.exists(); Path('c_started').touch()")
        second = "from pathlib import Path; assert Path('a_done').exists()"
        workflow = self.workflow({
            "a": {"argv": [sys.executable, "-c", first], "resources": ["db", "network"]},
            "b": {"argv": [sys.executable, "-c", second], "resources": ["network", "db"]},
            "c": {"argv": [sys.executable, "-c", independent], "resources": ["other"]},
        })
        events = []
        result = run_workflow(workflow, jobs=2, on_event=events.append)
        self.assertEqual(result["status"], "succeeded", result)
        lifecycle = [(event["event"], event.get("task")) for event in events]
        self.assertLess(lifecycle.index(("task_started", "c")), lifecycle.index(("task_finished", "a")))
        self.assertLess(lifecycle.index(("task_finished", "a")), lifecycle.index(("task_started", "b")))
        self.assertEqual(result["tasks"][0]["provenance"]["resources"], ["db", "network"])
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_resources_are_released_after_failure_with_keep_going(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(2)"], "resources": ["db"]},
            "next": {"argv": [sys.executable, "-c", "pass"], "resources": ["db"]},
            "blocked": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"], "resources": ["db"]},
        })
        result = run_workflow(workflow, jobs=2, keep_going=True)
        self.assertEqual(result["status"], "failed")
        self.assertEqual({task["name"]: task["status"] for task in result["tasks"]},
                         {"fail": "failed", "next": "succeeded", "blocked": "skipped"})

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

    def test_keep_going_finishes_independent_branches_and_records_skips(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(3)"]},
            "blocked": {"argv": [sys.executable, "-c", "open('bad', 'w').close()"], "depends_on": ["fail"]},
            "downstream": {"argv": [sys.executable, "-c", "open('bad2', 'w').close()"], "depends_on": ["blocked"]},
            "independent": {"argv": [sys.executable, "-c", "open('ok', 'w').close()"], "outputs": ["ok"]},
            "finish": {"argv": [sys.executable, "-c", "open('done', 'w').close()"], "depends_on": ["independent"]},
        })
        for jobs in (1, 3):
            with self.subTest(jobs=jobs):
                result = run_workflow(workflow, jobs=jobs, keep_going=True)
                tasks = {task["name"]: task for task in result["tasks"]}
                self.assertEqual(result["status"], "failed")
                self.assertEqual({name: task["status"] for name, task in tasks.items()}, {
                    "fail": "failed", "blocked": "skipped", "downstream": "skipped",
                    "independent": "succeeded", "finish": "succeeded",
                })
                self.assertEqual(tasks["blocked"]["blocked_by"], ["fail"])
                self.assertEqual(tasks["downstream"]["blocked_by"], ["blocked"])
                self.assertFalse((self.root / "bad").exists())
                self.assertFalse((self.root / "bad2").exists())
                self.assertTrue((self.root / "done").exists())
                self.assertEqual(show_run(result["id"], self.root), result)
                self.assertEqual(audit_state(self.root)["status"], "ok")
                public = {task["name"]: task for task in public_run(result)["tasks"]}
                self.assertEqual(public["blocked"]["dependencies"], ["fail"])
                self.assertEqual(public["downstream"]["blocked_by"], ["blocked"])
                self.assertIn("Bloqueada por: fail", render_report(result["id"], self.root))

    def test_resume_reuses_successful_independent_branch(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "from pathlib import Path; assert Path('allow').exists()"]},
            "independent": {"argv": [sys.executable, "-c", "open('ok', 'w').close()"], "outputs": ["ok"]},
            "after": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
        })
        failed = run_workflow(workflow, keep_going=True)
        (self.root / "allow").touch()
        resumed = run_workflow(workflow, resume=failed["id"], keep_going=True)
        self.assertEqual(resumed["status"], "succeeded")
        self.assertEqual({task["name"]: task["status"] for task in resumed["tasks"]}["independent"], "resumed")

    def test_rejects_invalid_worker_counts(self):
        workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"]}})
        for jobs in (0, -1, True):
            with self.subTest(jobs=jobs), self.assertRaises(WorkflowError):
                run_workflow(workflow, jobs=jobs)


if __name__ == "__main__":
    unittest.main()
