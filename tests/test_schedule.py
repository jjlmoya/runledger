import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.model import WorkflowError, load_workflow
from runledger.schedule import estimate_scaling, estimate_schedule, plan_schedule
from runledger.engine import run_workflow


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

    def test_generated_estimates_respect_timing_and_resource_bounds(self):
        def reference_rows(workflow, order, durations, jobs):
            pending, done, held, running, rows = set(order), set(), set(), {}, []
            now = 0
            while pending or running:
                for name in order:
                    if len(running) == jobs:
                        break
                    task = workflow.tasks[name]
                    if name not in pending or not set(task.depends_on) <= done or held.intersection(task.resources):
                        continue
                    pending.remove(name)
                    held.update(task.resources)
                    running[name] = now + durations[name]
                    rows.append({"name": name, "start_seconds": now, "finish_seconds": running[name]})
                now = min(running.values())
                for name in list(running):
                    if running[name] == now:
                        del running[name]
                        held.difference_update(workflow.tasks[name].resources)
                        done.add(name)
            return rows

        for seed in range(40):
            rng = random.Random(seed)
            tasks, durations = {}, {}
            for index in range(25):
                name = f"t{index}"
                tasks[name] = {
                    "argv": [sys.executable, "-c", "pass"],
                    "depends_on": [f"t{i}" for i in range(index) if rng.random() < 0.1],
                    "resources": [r for r in ("db", "network", "browser") if rng.random() < 0.25],
                }
                durations[name] = rng.randrange(9)
            self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
            workflow = load_workflow(self.manifest)
            order = workflow.plan()
            record = {
                "id": "generated", "status": "succeeded",
                "workflow": {"file": workflow.source_name, "sha256": workflow.source_sha256},
                "planned_tasks": order,
                "task_dependencies": {name: list(workflow.tasks[name].depends_on) for name in order},
                "tasks": [{"name": name, "status": "succeeded", "elapsed_seconds": durations[name]} for name in order],
            }
            for targets in (None, ["t24"]):
                selected = set(workflow.plan(targets))
                for jobs in (1, 2, 4, 8):
                    with self.subTest(seed=seed, targets=targets, jobs=jobs):
                        estimate = estimate_schedule(workflow, record, targets, jobs=jobs)
                        self.assertEqual(estimate["status"], "estimated")
                        rows = estimate["tasks"]
                        self.assertEqual(rows, reference_rows(workflow, workflow.plan(targets), durations, jobs))
                        times = {row["name"]: (row["start_seconds"], row["finish_seconds"]) for row in rows}
                        self.assertEqual(len(rows), len(selected))
                        self.assertEqual(set(times), selected)
                        for name, (start, finish) in times.items():
                            self.assertEqual(finish - start, durations[name])
                            for parent in workflow.tasks[name].depends_on:
                                self.assertLessEqual(times[parent][1], start)
                        boundaries = sorted({time for interval in times.values() for time in interval})
                        for left, right in zip(boundaries, boundaries[1:]):
                            active = [name for name, (start, finish) in times.items() if start <= left < finish]
                            self.assertLessEqual(len(active), jobs)
                            held = set()
                            for name in active:
                                self.assertFalse(held.intersection(workflow.tasks[name].resources))
                                held.update(workflow.tasks[name].resources)
                        self.assertEqual(estimate["estimated_seconds"], max(end for _, end in times.values()))
                        self.assertEqual(estimate["serial_seconds"], sum(durations[name] for name in selected))
                        self.assertLessEqual(estimate["critical_path_seconds"], estimate["estimated_seconds"])
                        self.assertTrue(all(value <= estimate["estimated_seconds"]
                                            for value in estimate["resource_seconds"].values()))
                        path = estimate["critical_path"]
                        self.assertTrue(set(path) <= selected)
                        self.assertTrue(all(parent in workflow.tasks[child].depends_on
                                            for parent, child in zip(path, path[1:])))
                        self.assertEqual(sum(durations[name] for name in path), estimate["critical_path_seconds"])
                        if jobs == 1:
                            self.assertEqual(estimate["estimated_seconds"], estimate["serial_seconds"])

    def test_estimate_simulates_worker_and_resource_contention(self):
        order = self.workflow.plan()
        durations = {"a": 5, "b": 2, "c": 3, "finish": 4}
        record = {"id": "baseline", "status": "succeeded", "workflow": {
            "file": self.workflow.source_name, "sha256": self.workflow.source_sha256},
            "planned_tasks": order, "task_dependencies": {
                name: list(self.workflow.tasks[name].depends_on) for name in order},
            "tasks": [{"name": name, "status": "succeeded", "elapsed_seconds": durations[name]} for name in order]}
        estimate = estimate_schedule(self.workflow, record, jobs=2)
        self.assertEqual(estimate["estimated_seconds"], 9)
        self.assertEqual(estimate["serial_seconds"], 14)
        self.assertEqual(estimate["speedup"], 1.555556)
        self.assertEqual(estimate["critical_path"], ["a", "finish"])
        self.assertEqual(estimate["critical_path_seconds"], 9)
        self.assertEqual(estimate["resource_seconds"], {"db": 7, "network": 3})
        self.assertEqual(estimate["tasks"], [
            {"name": "a", "start_seconds": 0, "finish_seconds": 5},
            {"name": "c", "start_seconds": 0, "finish_seconds": 3},
            {"name": "b", "start_seconds": 5, "finish_seconds": 7},
            {"name": "finish", "start_seconds": 5, "finish_seconds": 9},
        ])
        self.assertEqual(estimate_schedule(self.workflow, record, jobs=1)["estimated_seconds"], 14)
        self.assertEqual(estimate_schedule(self.workflow, record, jobs=1)["speedup"], 1)
        record["tasks"][1]["elapsed_seconds"] = 20
        constrained = estimate_schedule(self.workflow, record, jobs=4)
        self.assertEqual(constrained["estimated_seconds"], 25)
        self.assertEqual(constrained["critical_path_seconds"], 20)
        self.assertEqual(constrained["resource_seconds"]["db"], 25)
        record["tasks"][1]["elapsed_seconds"] = 2
        record["tasks"][1]["status"] = "cached"
        self.assertEqual(estimate_schedule(self.workflow, record, ["finish"], jobs=2)["estimated_seconds"], 9)
        record["tasks"][1]["status"] = "succeeded"
        record["task_dependencies"]["c"] = ["a"]
        self.assertEqual(estimate_schedule(self.workflow, record)["reason"], "different_dependencies")
        record["task_dependencies"]["c"] = []
        record["tasks"][0]["status"] = "cached"
        self.assertEqual(estimate_schedule(self.workflow, record)["reason"], "missing_fresh_tasks")
        record["workflow"]["sha256"] = "0" * 64
        self.assertEqual(estimate_schedule(self.workflow, record)["reason"], "different_workflow")
        with self.assertRaises(WorkflowError):
            estimate_schedule(self.workflow, record, jobs=0)

    def test_estimate_cli_uses_saved_run_without_executing(self):
        self.manifest.write_text(json.dumps({"tasks": {"a": {"argv": [sys.executable, "-c", "pass"]}}}))
        workflow = load_workflow(self.manifest)
        record = run_workflow(workflow, use_cache=False)
        cli = subprocess.run([sys.executable, "-m", "runledger", "plan", str(self.manifest),
                              "--estimate-from", record["id"], "--jobs", "2", "--json"], capture_output=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), estimate_schedule(workflow, record, jobs=2))
        conflict = subprocess.run([sys.executable, "-m", "runledger", "plan", str(self.manifest),
                                   "--estimate-from", record["id"], "--schedule"], capture_output=True)
        self.assertEqual(conflict.returncode, 2)

    def test_scaling_compares_workers_and_preserves_unavailable_results(self):
        order = self.workflow.plan()
        durations = {"a": 5, "b": 2, "c": 3, "finish": 4}
        record = {"id": "baseline", "status": "succeeded", "workflow": {
            "file": self.workflow.source_name, "sha256": self.workflow.source_sha256},
            "planned_tasks": order, "task_dependencies": {
                name: list(self.workflow.tasks[name].depends_on) for name in order},
            "tasks": [{"name": name, "status": "succeeded", "elapsed_seconds": durations[name]} for name in order]}
        scaling = estimate_scaling(self.workflow, record, max_jobs=4)
        self.assertEqual(scaling["status"], "estimated")
        self.assertEqual([point["estimated_seconds"] for point in scaling["points"]], [14, 9, 9, 9])
        self.assertEqual([point["saved_seconds"] for point in scaling["points"]], [None, 5, 0, 0])
        for point in scaling["points"]:
            estimate = estimate_schedule(self.workflow, record, jobs=point["jobs"])
            self.assertEqual(point["speedup"], estimate["speedup"])
        for invalid in (0, 65, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(WorkflowError):
                estimate_scaling(self.workflow, record, max_jobs=invalid)
        record["workflow"]["sha256"] = "0" * 64
        self.assertEqual(estimate_scaling(self.workflow, record, max_jobs=4), {
            "baseline_id": "baseline", "status": "unavailable", "reason": "different_workflow", "points": []})

    def test_scaling_cli_requires_a_baseline_and_excludes_other_modes(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-m", "runledger", "plan", str(self.manifest), *args],
                                  capture_output=True)
        self.manifest.write_text(json.dumps({"tasks": {"a": {"argv": [sys.executable, "-c", "pass"]}}}))
        workflow = load_workflow(self.manifest)
        record = run_workflow(workflow, use_cache=False)
        result = cli("--estimate-from", record["id"], "--scale-to", "3", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), estimate_scaling(workflow, record, max_jobs=3))
        for args in (("--scale-to", "2"), ("--estimate-from", record["id"], "--scale-to", "0"),
                     ("--estimate-from", record["id"], "--scale-to", "2", "--jobs", "1"),
                     ("--estimate-from", record["id"], "--scale-to", "2", "--schedule"),
                     ("--estimate-from", record["id"], "--scale-to", "2", "--dot")):
            with self.subTest(args=args):
                self.assertEqual(cli(*args).returncode, 2)

    def test_zero_duration_estimate_has_no_speedup(self):
        order = self.workflow.plan()
        record = {"id": "zero", "status": "succeeded", "workflow": {
            "file": self.workflow.source_name, "sha256": self.workflow.source_sha256},
            "planned_tasks": order, "task_dependencies": {
                name: list(self.workflow.tasks[name].depends_on) for name in order},
            "tasks": [{"name": name, "status": "succeeded", "elapsed_seconds": 0} for name in order]}
        result = estimate_schedule(self.workflow, record, jobs=3)
        self.assertEqual(result["estimated_seconds"], 0)
        self.assertIsNone(result["speedup"])
        self.assertEqual(result["critical_path_seconds"], 0)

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
