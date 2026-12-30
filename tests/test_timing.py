import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.audit import audit_state
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.storage import write_json
from runledger.timing import analyze_timing, compare_timing, run_timing, task_time_budget, wall_time_budget


class TimingTests(unittest.TestCase):
    def record(self):
        return {
            "id": "a" * 32, "status": "succeeded",
            "workflow": {"file": "workflow.json", "sha256": "a" * 64},
            "jobs": 1, "options": {"use_cache": True, "restore": False, "keep_going": False, "resume": None},
            "started_at": "2026-01-01T00:00:00+00:00", "finished_at": "2026-01-01T00:00:10+00:00",
            "planned_tasks": ["a", "b", "c", "end"],
            "task_dependencies": {"a": [], "b": [], "c": ["a"], "end": ["b", "c"]},
            "tasks": [{"name": name, "status": "succeeded", "elapsed_seconds": seconds}
                      for name, seconds in (("a", 3), ("b", 5), ("c", 4), ("end", 2))],
        }

    def test_longest_chain_and_wall_time(self):
        result = analyze_timing(self.record())
        self.assertTrue(result["complete"])
        self.assertEqual(result["critical_path"], ["a", "c", "end"])
        self.assertEqual(result["critical_path_seconds"], 9)
        self.assertEqual(result["task_seconds"], 14)
        self.assertEqual(result["wall_seconds"], 10)

    def test_missing_and_invalid_data_do_not_claim_a_critical_path(self):
        record = self.record()
        record["tasks"].pop()
        result = analyze_timing(record)
        self.assertFalse(result["complete"])
        self.assertEqual(result["missing"], ["end"])
        self.assertIsNone(result["critical_path"])
        record = self.record()
        record["task_dependencies"]["a"] = ["end"]
        self.assertFalse(analyze_timing(record)["valid_dependencies"])
        record = self.record()
        del record["task_dependencies"]
        self.assertFalse(analyze_timing(record)["complete"])
        record = self.record()
        record["status"] = "interrupted"
        self.assertIsNone(analyze_timing(record)["critical_path"])
        record["status"] = "running"
        with self.assertRaises(WorkflowError):
            analyze_timing(record)

    def test_legacy_provenance_and_zero_duration_chain(self):
        record = self.record()
        graph = record.pop("task_dependencies")
        for task in record["tasks"]:
            task["elapsed_seconds"] = 0
            task["provenance"] = {"dependencies": {name: {} for name in graph[task["name"]]}}
        result = analyze_timing(record)
        self.assertTrue(result["complete"])
        self.assertEqual(result["critical_path"][-1], "end")
        self.assertEqual(result["critical_path_seconds"], 0)

    def test_successful_record_with_unsuccessful_task_cannot_supply_a_budget(self):
        baseline = analyze_timing(self.record())
        for status in ("failed", "skipped", "interrupted", "running", None):
            with self.subTest(status=status):
                record = self.record()
                record["tasks"][0]["status"] = status
                timing = analyze_timing(record)
                self.assertFalse(timing["complete"])
                self.assertEqual(timing["invalid_outcomes"], ["a"])
                self.assertIsNone(timing["critical_path"])
                for budget in (wall_time_budget, task_time_budget):
                    self.assertEqual(budget(baseline, timing, 10)["reason"], "incomplete_measurements")
        for status in ("succeeded", "cached", "restored", "resumed"):
            record = self.record()
            record["tasks"][0]["status"] = status
            self.assertTrue(analyze_timing(record)["complete"])

    def test_comparison_handles_changed_added_and_removed_tasks(self):
        baseline = analyze_timing(self.record())
        record = self.record()
        record["id"] = "b" * 32
        record["tasks"][0]["elapsed_seconds"] = 1
        record["tasks"].append({"name": "extra", "status": "succeeded", "elapsed_seconds": 4})
        record["planned_tasks"].append("extra")
        record["task_dependencies"]["extra"] = []
        current = analyze_timing(record)
        comparison = compare_timing(baseline, current)
        self.assertEqual(comparison["task_delta_seconds"], 2)
        self.assertEqual(comparison["critical_path_delta_seconds"], -2)
        self.assertEqual(comparison["tasks"][0]["delta_seconds"], -2)
        self.assertIsNone(comparison["tasks"][-1]["delta_seconds"])
        reverse = compare_timing(current, baseline)
        self.assertIsNone(reverse["tasks"][-1]["after_status"])
        record["status"] = "failed"
        incomplete = compare_timing(baseline, analyze_timing(record))
        self.assertIsNone(incomplete["task_delta_seconds"])
        self.assertIsNone(incomplete["critical_path_delta_seconds"])

    def test_wall_budget_boundaries_and_unavailable_data(self):
        before = analyze_timing(self.record())
        record = self.record()
        record["finished_at"] = "2026-01-01T00:00:12+00:00"
        after = analyze_timing(record)
        self.assertEqual(wall_time_budget(before, after, 2)["status"], "within_budget")
        self.assertEqual(wall_time_budget(before, after, 1.99)["status"], "regressed")
        self.assertEqual(wall_time_budget(after, before, 0)["status"], "within_budget")
        for limit in (-1, float("nan"), float("inf"), True):
            with self.assertRaises(WorkflowError):
                wall_time_budget(before, after, limit)
        record["status"] = "failed"
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 2)["reason"], "incomplete_measurements")
        record["status"] = "succeeded"
        record["planned_tasks"].append("extra")
        record["task_dependencies"]["extra"] = []
        record["tasks"].append({"name": "extra", "status": "succeeded", "elapsed_seconds": 1})
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 2)["reason"], "different_tasks")

    def test_wall_budget_rejects_different_execution_conditions(self):
        before = analyze_timing(self.record())
        record = self.record()
        record["jobs"] = 2
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "different_execution_conditions")
        record["jobs"] = 1
        record["options"]["run_timeout"] = 30
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "different_execution_conditions")
        del record["options"]["run_timeout"]
        record["options"]["force"] = ["build"]
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "different_execution_conditions")
        del record["options"]["force"]
        record["tasks"][0]["status"] = "cached"
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "different_task_outcomes")
        del record["options"]
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "missing_execution_conditions")

    def test_wall_budget_rejects_changed_dependency_graph(self):
        before = analyze_timing(self.record())
        record = self.record()
        record["task_dependencies"]["c"] = ["b"]
        self.assertEqual(wall_time_budget(before, analyze_timing(record), 0)["reason"], "different_dependencies")

    def test_budgets_require_matching_workflow_identity(self):
        before = analyze_timing(self.record())
        record = self.record()
        record["workflow"] = {"file": "other.json", "sha256": "a" * 64}
        for budget in (wall_time_budget, task_time_budget):
            self.assertEqual(budget(before, analyze_timing(record), 0)["reason"], "different_workflows")
            record["workflow"] = {}
            self.assertEqual(budget(before, analyze_timing(record), 0)["reason"], "missing_workflow_identity")
            record["workflow"] = {"file": "workflow.json", "sha256": "b" * 64}
            self.assertEqual(budget(before, analyze_timing(record), 0)["status"], "within_budget")
            record["workflow"] = {"file": "other.json"}

    def test_local_cli_rejects_different_workflow_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            first_file, second_file = root / "first.json", root / "second.json"
            definition = json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}})
            first_file.write_text(definition)
            second_file.write_text(definition)
            first = run_workflow(load_workflow(first_file))
            second = run_workflow(load_workflow(second_file))
            command = [sys.executable, "-m", "runledger", "timing", second["id"], "--root", str(root),
                       "--baseline", first["id"], "--max-regression", "100", "--max-task-regression", "100", "--json"]
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            output = json.loads(result.stdout)
            for key in ("budget", "task_budget"):
                self.assertEqual(output[key]["reason"], "different_workflows")

    def test_task_budget_detects_regression_hidden_by_total_time(self):
        before = analyze_timing(self.record())
        record = self.record()
        record["tasks"][0]["elapsed_seconds"] += 3
        record["tasks"][1]["elapsed_seconds"] -= 3
        after = analyze_timing(record)
        self.assertEqual(wall_time_budget(before, after, 0)["status"], "within_budget")
        budget = task_time_budget(before, after, 2)
        self.assertEqual(budget["status"], "regressed")
        self.assertEqual([task["name"] for task in budget["tasks"] if task["regressed"]], ["a"])
        self.assertEqual(task_time_budget(before, after, 3)["status"], "within_budget")
        record["jobs"] = 2
        self.assertEqual(task_time_budget(before, analyze_timing(record), 0)["reason"], "different_execution_conditions")
        for limit in (-1, float("nan"), float("inf"), True):
            with self.assertRaises(WorkflowError):
                task_time_budget(before, after, limit)

    def test_cli_wall_budget_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            manifest = root / "flow.json"
            manifest.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}}))
            first = run_workflow(load_workflow(manifest))
            second = run_workflow(load_workflow(manifest))
            first.update(started_at="2026-01-01T00:00:00+00:00", finished_at="2026-01-01T00:00:10+00:00")
            second.update(started_at="2026-01-01T00:00:00+00:00", finished_at="2026-01-01T00:00:12+00:00")
            first["tasks"][0]["elapsed_seconds"] = 1
            second["tasks"][0]["elapsed_seconds"] = 3
            for record in (first, second):
                write_json(root / ".runledger" / "runs" / record["id"] / "record.json", record)
            command = [sys.executable, "-m", "runledger", "timing", second["id"], "--root", str(root), "--json"]
            for limit, code, status in (("2", 0, "within_budget"), ("1", 1, "regressed")):
                result = subprocess.run([*command, "--baseline", first["id"], "--max-regression", limit], capture_output=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["budget"]["status"], status)
            for limit, code, status in (("2", 0, "within_budget"), ("1", 1, "regressed")):
                result = subprocess.run([*command, "--baseline", first["id"], "--max-task-regression", limit], capture_output=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["task_budget"]["status"], status)
            for extra in (["--max-regression", "1"], ["--baseline", first["id"], "--max-regression", "nan"]):
                self.assertEqual(subprocess.run([*command, *extra], capture_output=True).returncode, 2)
            first["status"] = "failed"
            write_json(root / ".runledger" / "runs" / first["id"] / "record.json", first)
            result = subprocess.run([*command, "--baseline", first["id"], "--max-regression", "2"], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["budget"]["status"], "unavailable")

    def test_real_parallel_run_and_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            manifest = root / "flow.json"
            command = [sys.executable, "-c", "pass"]
            manifest.write_text(json.dumps({"tasks": {
                "first": {"argv": command}, "other": {"argv": command},
                "end": {"argv": command, "depends_on": ["first", "other"]},
            }}), encoding="utf-8")
            run = run_workflow(load_workflow(manifest), jobs=2)
            result = run_timing(run["id"], root)
            self.assertTrue(result["complete"])
            self.assertEqual(result["critical_path"][-1], "end")
            cli = subprocess.run([sys.executable, "-m", "runledger", "timing", run["id"],
                                  "--root", str(root), "--json"], capture_output=True, check=True)
            self.assertEqual(json.loads(cli.stdout), result)
            second = run_workflow(load_workflow(manifest), jobs=2)
            comparison = subprocess.run([sys.executable, "-m", "runledger", "timing", second["id"],
                                         "--baseline", run["id"], "--root", str(root), "--json"],
                                        capture_output=True, check=True)
            self.assertEqual(json.loads(comparison.stdout), run_timing(second["id"], root, baseline=run["id"]))
            run["task_dependencies"]["end"] = ["first"]
            write_json(root / ".runledger" / "runs" / run["id"] / "record.json", run)
            self.assertFalse(run_timing(run["id"], root)["complete"])
            self.assertIn("inconsistent_task_graph", {issue["code"] for issue in audit_state(root)["issues"]})


if __name__ == "__main__":
    unittest.main()
