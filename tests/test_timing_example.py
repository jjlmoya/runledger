import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.timing import run_timing


class TimingExampleTests(unittest.TestCase):
    def test_example_detects_slow_aggregation_with_unchanged_report(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "timing-budget"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            shutil.copytree(source, root, ignore=shutil.ignore_patterns("build", ".runledger", "__pycache__"))
            manifest = root / "workflow.json"
            definition = json.loads(manifest.read_text())
            for task in definition["tasks"].values():
                task["argv"][0] = sys.executable
            manifest.write_text(json.dumps(definition))
            workflow = load_workflow(manifest)
            before = run_workflow(workflow, use_cache=False)
            report = (root / "build" / "report.md").read_text()
            (root / "workload.json").write_text('{"aggregate_delay_seconds": 0.8}')
            after = run_workflow(workflow, use_cache=False)
            self.assertEqual(after["status"], "succeeded")
            self.assertEqual((root / "build" / "report.md").read_text(), report)
            self.assertIn("| Notebook | 20 |", report)
            budget = run_timing(after["id"], root, baseline=before["id"], max_task_regression_seconds=0.3)["task_budget"]
            self.assertEqual(budget["status"], "regressed")
            self.assertTrue(next(task for task in budget["tasks"] if task["name"] == "summarize")["regressed"])
