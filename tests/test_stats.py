import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.report import render_stats
from runledger.stats import run_stats, summarize_runs


def record(seconds, *, status="succeeded", task_status="succeeded", jobs=1):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return {"id": f"{seconds:032x}", "status": status, "started_at": start.isoformat(),
            "finished_at": (start + timedelta(seconds=seconds)).isoformat(), "jobs": jobs,
            "workflow": {"file": "flow.json", "sha256": "a" * 64},
            "options": {"use_cache": True, "restore": False, "keep_going": False, "resume": None},
            "planned_tasks": ["build"], "task_dependencies": {"build": []},
            "tasks": [{"name": "build", "status": task_status, "elapsed_seconds": seconds}]}


class StatsTests(unittest.TestCase):
    def test_run_deadlines_are_separate_and_reported(self):
        regular, limited, longer, same = (record(n) for n in range(1, 5))
        limited["options"]["run_timeout"] = 30
        longer["options"]["run_timeout"] = 60
        same["options"]["run_timeout"] = 30.0
        result = summarize_runs([regular, limited, longer, same])
        self.assertEqual([group["count"] for group in result["groups"]], [1, 2, 1])
        self.assertNotIn("run_timeout", result["groups"][0]["options"])
        self.assertEqual(result["groups"][1]["options"]["run_timeout"], 30)
        self.assertIn("Run time limit: 30 s", render_stats(result, language="en"))
        limited["options"]["run_timeout"] = float("nan")
        self.assertEqual(summarize_runs([limited])["skipped"], {"missing_conditions": 1})

    def test_forced_tasks_are_separate_execution_conditions(self):
        regular, forced = record(1), record(2)
        forced["options"]["force"] = ["build"]
        result = summarize_runs([regular, forced])
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(result["groups"][1]["options"]["force"], ["build"])
        self.assertIn("Forced tasks: build", render_stats(result, language="en"))

    def test_distributions_and_separate_conditions(self):
        records = [record(n) for n in range(1, 21)]
        records += [record(2, task_status="cached"), record(3, jobs=2), record(4, status="failed")]
        legacy = record(5)
        del legacy["workflow"]
        records.append(legacy)
        result = summarize_runs(records)
        self.assertEqual(result["examined"], 24)
        self.assertEqual(result["skipped"], {"not_succeeded": 1, "missing_conditions": 1})
        self.assertEqual(len(result["groups"]), 3)
        group = result["groups"][0]
        expected = {"min": 1, "median": 10.5, "p95": 19, "max": 20}
        self.assertEqual(group["wall_seconds"], expected)
        self.assertEqual(group["tasks"]["build"], expected)
        self.assertEqual(group["critical_path_seconds"], expected)
        self.assertEqual(group["count"], 20)

    def test_incomplete_measurements_are_skipped(self):
        incomplete = record(1)
        del incomplete["tasks"][0]["elapsed_seconds"]
        self.assertEqual(summarize_runs([incomplete])["skipped"], {"incomplete_measurements": 1})
        with self.assertRaises(WorkflowError):
            run_stats(limit=0)

    def test_resume_policy_is_separate_even_when_no_task_was_reused(self):
        resumed = record(2)
        resumed["options"]["resume"] = "a" * 32
        result = summarize_runs([record(1), resumed])
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual([group["options"]["resume"] for group in result["groups"]], [False, True])
        del resumed["options"]["resume"]
        self.assertEqual(summarize_runs([resumed])["skipped"], {"missing_conditions": 1})

    def test_markdown_is_bilingual_and_escapes_names(self):
        sample = record(2)
        sample["workflow"]["file"] = "flow|<script>.json"
        sample["secret"] = "private-value"
        result = summarize_runs([sample])
        english = render_stats(result, language="en")
        self.assertIn("# Runledger historical timings", english)
        self.assertIn(r"flow\|&lt;script&gt;.json", english)
        self.assertIn("| build | succeeded | 2 | 2 | 2 | 2 |", english)
        self.assertNotIn("private-value", english)
        self.assertIn("# Tiempos históricos de Runledger", render_stats(result))
        self.assertIn("No comparable measurements", render_stats(summarize_runs([]), language="en"))

    def test_cli_uses_recent_local_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            flow = root / "flow.json"
            flow.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}}))
            run_workflow(load_workflow(flow))
            run_workflow(load_workflow(flow))
            result = run_stats(root, limit=1)
            self.assertEqual(result["examined"], 1)
            self.assertEqual(result["groups"][0]["count"], 1)
            cli = subprocess.run([sys.executable, "-m", "runledger", "stats", "--root", str(root), "--json"],
                                 capture_output=True, check=True)
            self.assertEqual(json.loads(cli.stdout), run_stats(root))
            markdown = subprocess.run([sys.executable, "-m", "runledger", "stats", "--root", str(root),
                                       "--markdown", "--language", "en"], capture_output=True, check=True)
            self.assertEqual(markdown.stdout.decode("utf-8"), render_stats(run_stats(root), language="en"))


if __name__ == "__main__":
    unittest.main()
