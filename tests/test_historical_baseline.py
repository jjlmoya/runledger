import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.storage import write_json
from runledger.timing import run_timing


class HistoricalBaselineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}}))
        self.workflow = load_workflow(manifest)

    def record(self, second, *, duration=None, sha="a", jobs=1, status="succeeded"):
        result = run_workflow(self.workflow, jobs=jobs, use_cache=False)
        result["started_at"] = f"2026-01-01T00:00:{second:02d}+00:00"
        result["finished_at"] = f"2026-01-01T00:00:{second:02d}.500000+00:00"
        result["workflow"]["sha256"] = sha * 64
        result["status"] = status
        result["tasks"][0]["elapsed_seconds"] = second if duration is None else duration
        write_json(self.root / ".runledger" / "runs" / result["id"] / "record.json", result)
        return result["id"]

    def test_median_uses_only_latest_comparable_definition_and_earlier_runs(self):
        self.record(1, duration=100, sha="b")
        first = self.record(2, duration=2)
        second = self.record(3, duration=10)
        third = self.record(4, duration=4)
        self.record(5, jobs=2)
        self.record(6, status="failed")
        current = self.record(7, duration=7, sha="c")
        self.record(8, duration=500)
        result = run_timing(current, self.root, baseline_history=5, min_samples=3,
                            max_task_regression_seconds=2)
        self.assertEqual(result["baseline_selection"]["run_ids"], [third, second, first])
        self.assertEqual(result["comparison"]["tasks"][0]["before_seconds"], 4)
        self.assertEqual(result["task_budget"]["tasks"][0]["delta_seconds"], 3)
        self.assertEqual(result["task_budget"]["status"], "regressed")
        command = [sys.executable, "-m", "runledger", "timing", current, "--root", str(self.root),
                   "--baseline-history", "5", "--min-samples", "3", "--max-task-regression", "2", "--json"]
        cli = subprocess.run(command, capture_output=True)
        self.assertEqual(cli.returncode, 1, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)

    def test_insufficient_samples_and_invalid_options(self):
        first = self.record(1)
        current = self.record(2)
        result = run_timing(current, self.root, baseline_history=5, min_samples=2, max_regression_seconds=1)
        self.assertEqual(result["baseline_selection"]["run_ids"], [first])
        self.assertEqual(result["budget"]["reason"], "insufficient_comparable_history")
        self.assertNotIn("comparison", result)
        cli = subprocess.run([sys.executable, "-m", "runledger", "timing", current, "--root", str(self.root),
                              "--baseline-history", "5", "--json"], capture_output=True)
        self.assertEqual(cli.returncode, 2, cli.stderr)
        for options in ({"baseline_history": 0}, {"baseline_history": True}, {"min_samples": 1},
                        {"baseline_history": 2, "min_samples": 3},
                        {"baseline_history": 2, "baseline_pinned": True},
                        {"baseline_history": 2, "baseline": first}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                run_timing(current, self.root, **options)
