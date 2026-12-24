import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.model import WorkflowError, load_workflow
from runledger.schedule import plan_schedule


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"
        command = [sys.executable, "-c", "raise RuntimeError('must not execute')"]
        self.manifest.write_text(json.dumps({"tasks": {
            "a": {"argv": command, "resources": ["db"]},
            "b": {"argv": command, "resources": ["db"]},
            "c": {"argv": command, "resources": ["network"]},
            "finish": {"argv": command, "depends_on": ["a", "c"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(self.manifest)

    def test_waves_respect_dependencies_resources_and_capacity(self):
        plan = plan_schedule(self.workflow, jobs=2)
        self.assertEqual(plan, {"jobs": 2, "task_count": 4, "waves": [
            {"tasks": ["a", "c"], "resources": ["db", "network"]},
            {"tasks": ["b", "finish"], "resources": ["db"]},
        ]})
        self.assertEqual([wave["tasks"] for wave in plan_schedule(self.workflow, jobs=1)["waves"]],
                         [["a"], ["b"], ["c"], ["finish"]])
        self.assertEqual([wave["tasks"] for wave in plan_schedule(self.workflow, ["finish"], jobs=3)["waves"]],
                         [["a", "c"], ["finish"]])
        self.assertFalse((self.root / ".runledger").exists())

    def test_generated_dags_have_feasible_complete_schedules(self):
        for seed in range(20):
            rng = random.Random(seed)
            tasks = {}
            for index in range(25):
                name = f"t{index}"
                tasks[name] = {"argv": [sys.executable, "-c", "pass"],
                               "depends_on": [f"t{i}" for i in range(index) if rng.random() < 0.1],
                               "resources": [r for r in ("db", "network", "browser") if rng.random() < 0.2]}
            self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
            workflow = load_workflow(self.manifest)
            for jobs in (1, 2, 5):
                with self.subTest(seed=seed, jobs=jobs):
                    plan = plan_schedule(workflow, ["t24"], jobs=jobs)
                    done = set()
                    for wave in plan["waves"]:
                        self.assertTrue(0 < len(wave["tasks"]) <= jobs)
                        held = set()
                        for name in wave["tasks"]:
                            self.assertNotIn(name, done)
                            self.assertTrue(set(workflow.tasks[name].depends_on) <= done)
                            self.assertFalse(held.intersection(workflow.tasks[name].resources))
                            held.update(workflow.tasks[name].resources)
                        self.assertEqual(set(wave["resources"]), held)
                        done.update(wave["tasks"])
                    self.assertEqual(done, set(workflow.plan(["t24"])))

    def test_invalid_jobs_and_targets(self):
        for jobs in (0, -1, True, 1.5):
            with self.subTest(jobs=jobs), self.assertRaises(WorkflowError):
                plan_schedule(self.workflow, jobs=jobs)
        with self.assertRaises(WorkflowError):
            plan_schedule(self.workflow, ["missing"])

    def test_cli_schedule_and_existing_plan(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-m", "runledger", "plan", str(self.manifest), *args],
                                  capture_output=True, timeout=10)
        scheduled = cli("--schedule", "--jobs", "2", "--json")
        self.assertEqual(scheduled.returncode, 0, scheduled.stderr)
        self.assertEqual(json.loads(scheduled.stdout), plan_schedule(self.workflow, jobs=2))
        self.assertEqual(json.loads(cli("--json").stdout), self.workflow.plan())
        self.assertEqual(cli("--schedule", "--jobs", "0").returncode, 2)
        self.assertEqual(cli("--jobs", "2").returncode, 2)
        self.assertFalse((self.root / ".runledger").exists())


if __name__ == "__main__":
    unittest.main()
