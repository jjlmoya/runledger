import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.timeline import analyze_timeline, render_timeline, run_timeline, timeline_trace


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.identifier = "a" * 32
        self.start = datetime(2026, 12, 25, tzinfo=timezone.utc)

    def event(self, kind, seconds, **fields):
        return {"schema_version": 1, "run_id": self.identifier, "event": kind,
                "timestamp": (self.start + timedelta(seconds=seconds)).isoformat(), **fields}

    def test_overlap_idle_and_skipped_tasks(self):
        tasks = [{"name": name, "status": status, "elapsed_seconds": elapsed, "returncode": code}
                 for name, status, elapsed, code in (("a", "succeeded", 3, 0), ("b", "succeeded", 4, 0),
                                                      ("c", "skipped", None, None))]
        record = {"id": self.identifier, "status": "failed", "jobs": 2,
                  "planned_tasks": ["a", "b", "c"], "tasks": tasks}
        events = [self.event("run_started", 0, jobs=2, tasks=["a", "b", "c"]),
                  self.event("task_started", 1, task="a"), self.event("task_started", 2, task="b"),
                  self.event("task_finished", 4, task="a", status="succeeded", elapsed_seconds=3, returncode=0),
                  self.event("task_finished", 6, task="b", status="succeeded", elapsed_seconds=4, returncode=0),
                  self.event("task_finished", 7, task="c", status="skipped", elapsed_seconds=None, returncode=None),
                  self.event("run_finished", 8, status="failed")]
        result = analyze_timeline(events, record)
        self.assertTrue(result["complete"])
        self.assertEqual((result["wall_seconds"], result["busy_seconds"], result["idle_seconds"], result["peak_tasks"]),
                         (8, 5, 3, 2))
        self.assertEqual(result["tasks"][-1]["start_seconds"], None)
        rendered = render_timeline(result, width=8)
        self.assertIn("| ###    |", rendered)
        self.assertIn("Pico 2", rendered)
        events[3]["timestamp"] = (self.start + timedelta(seconds=0)).isoformat()
        with self.assertRaisesRegex(WorkflowError, "cronológicas"):
            analyze_timeline(events, record)

    def test_unfinished_task_has_unknown_aggregate_metrics(self):
        record = {"id": self.identifier, "status": "interrupted", "jobs": 1, "planned_tasks": ["a"],
                  "tasks": [{"name": "a", "status": "interrupted"}]}
        events = [self.event("run_started", 0, jobs=1, tasks=["a"]), self.event("task_started", 1, task="a"),
                  self.event("run_finished", 3, status="interrupted")]
        result = analyze_timeline(events, record)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["busy_seconds"])
        self.assertIsNone(result["peak_tasks"])
        self.assertIsNone(result["tasks"][0]["end_seconds"])
        with self.assertRaisesRegex(WorkflowError, "incompleta"):
            timeline_trace(result)

    def test_trace_assigns_nonoverlapping_lanes_and_omits_skipped_tasks(self):
        result = {"run_id": self.identifier, "complete": True, "tasks": [
            {"name": name, "start_seconds": start, "end_seconds": end, "status": status}
            for name, start, end, status in (
                ("a", 0.1, 3, "succeeded"), ("b", 1, 2, "failed"),
                ("c", 2, 4, "succeeded"), ("skip", None, None, "skipped"))]}
        trace = timeline_trace(result)
        self.assertEqual(trace["displayTimeUnit"], "ms")
        spans = [event for event in trace["traceEvents"] if event["ph"] == "X"]
        self.assertEqual([(e["name"], e["tid"], e["ts"], e["dur"]) for e in spans], [
            ("a", 1, 100000, 2900000), ("b", 2, 1000000, 1000000), ("c", 2, 2000000, 2000000)])
        self.assertEqual(spans[1]["args"], {"status": "failed"})
        self.assertEqual(len([e for e in trace["traceEvents"] if e["name"] == "thread_name"]), 2)

    def test_real_journal_and_cli(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            manifest = root / "workflow.json"
            manifest.write_text(json.dumps({"tasks": {name: {"argv": [sys.executable, "-c", "pass"]}
                                                      for name in ("one", "two")}}), encoding="utf-8")
            record = run_workflow(load_workflow(manifest), jobs=2)
            result = run_timeline(record["id"], root)
            self.assertTrue(result["complete"])
            self.assertEqual(result["peak_tasks"], 2)
            self.assertEqual({task["name"] for task in result["tasks"]}, {"one", "two"})
            cli = subprocess.run([sys.executable, "-m", "runledger", "timeline", record["id"], "--root", scratch, "--json"],
                                 capture_output=True, check=True, timeout=10)
            self.assertEqual(json.loads(cli.stdout), result)
            trace = subprocess.run([sys.executable, "-m", "runledger", "timeline", record["id"], "--root", scratch, "--trace"],
                                   capture_output=True, check=True, timeout=10)
            self.assertEqual(json.loads(trace.stdout), timeline_trace(result))
            conflict = subprocess.run([sys.executable, "-m", "runledger", "timeline", record["id"], "--trace", "--json"],
                                      capture_output=True, timeout=10)
            self.assertEqual(conflict.returncode, 2)
