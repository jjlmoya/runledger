import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.pins import set_pin
from runledger.storage import write_json
from runledger.timing import run_timing


class PinnedTimingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}}))
        self.workflow = load_workflow(manifest)

    def record(self, second, *, jobs=1, pin=False):
        result = run_workflow(self.workflow, jobs=jobs, use_cache=False)
        result["started_at"] = f"2026-01-01T00:00:{second:02d}+00:00"
        result["finished_at"] = f"2026-01-01T00:00:{second:02d}.500000+00:00"
        result["tasks"][0]["elapsed_seconds"] = second / 10
        write_json(self.root / ".runledger" / "runs" / result["id"] / "record.json", result)
        if pin:
            set_pin(result["id"], self.root)
        return result["id"]

    def test_selects_latest_earlier_comparable_pin(self):
        self.record(1, pin=True)
        expected = self.record(2, pin=True)
        self.record(3, jobs=2, pin=True)
        current = self.record(4, pin=True)
        self.record(5, pin=True)
        result = run_timing(current, self.root, baseline_pinned=True, max_task_regression_seconds=0.1)
        self.assertEqual(result["baseline_selection"]["id"], expected)
        self.assertEqual(result["comparison"]["baseline_id"], expected)
        self.assertEqual(result["task_budget"]["status"], "regressed")
        cli = subprocess.run([sys.executable, "-m", "runledger", "timing", current, "--root", str(self.root),
                              "--baseline-pinned", "--max-task-regression", "0.1", "--json"], capture_output=True)
        self.assertEqual(cli.returncode, 1, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["baseline_selection"]["id"], expected)

    def test_no_comparable_pin_is_unavailable_and_fails_gate(self):
        self.record(1, jobs=2, pin=True)
        current = self.record(2, pin=True)
        self.record(3, pin=True)
        result = run_timing(current, self.root, baseline_pinned=True, max_regression_seconds=1,
                            max_task_regression_seconds=1)
        self.assertEqual(result["baseline_selection"]["reason"], "no_comparable_pinned_run")
        self.assertEqual(result["budget"]["status"], "unavailable")
        self.assertEqual(result["task_budget"]["status"], "unavailable")
        self.assertNotIn("comparison", result)
        command = [sys.executable, "-m", "runledger", "timing", current, "--root", str(self.root), "--baseline-pinned", "--json"]
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
        self.assertEqual(subprocess.run([*command, "--baseline", current], capture_output=True).returncode, 2)
        with self.assertRaises(WorkflowError):
            run_timing(current, self.root, baseline=current, baseline_pinned=True)
        with self.assertRaises(WorkflowError):
            run_timing(current, self.root, baseline_pinned=True, max_regression_seconds=float("nan"))

    def test_wall_budget_skips_pins_without_wall_measurement(self):
        first = self.record(1, pin=True)
        second = self.record(2, pin=True)
        path = self.root / ".runledger" / "runs" / second / "record.json"
        record = json.loads(path.read_text())
        del record["finished_at"]
        write_json(path, record)
        current = self.record(3)
        self.assertEqual(run_timing(current, self.root, baseline_pinned=True)["baseline_selection"]["id"], second)
        self.assertEqual(run_timing(current, self.root, baseline_pinned=True,
                                    max_regression_seconds=1)["baseline_selection"]["id"], first)
