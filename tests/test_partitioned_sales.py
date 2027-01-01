import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import load_workflow
from tools.benchmark_partitioned import measure

ROOT = Path(__file__).resolve().parents[1]


class PartitionedSalesTests(unittest.TestCase):
    def test_partial_rebuild_matches_full_report_and_preserves_other_region(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "sales"
            shutil.copytree(ROOT / "examples/partitioned-sales", project,
                            ignore=shutil.ignore_patterns("data", "build", ".runledger", "__pycache__"))
            def command(*args):
                return subprocess.run([sys.executable, *args], cwd=project, capture_output=True, text=True, timeout=30)
            self.assertEqual(command("generate.py", "--rows", "1").returncode, 0)
            original = (project / "data/east.csv").read_bytes()
            self.assertNotEqual(command("generate.py", "--rows", "2").returncode, 0)
            self.assertEqual((project / "data/east.csv").read_bytes(), original)
            workflow = load_workflow(project / "workflow.json")
            self.assertEqual(run_workflow(workflow)["status"], "succeeded")
            initial = (project / "build/report.md").read_text(encoding="utf-8")
            self.assertIn("| Notebook | 1 | 1.25 |", initial)
            self.assertIn("| Pencil | 1 | 1.54 |", initial)
            self.assertEqual(command("add_sale.py", "east").returncode, 0)
            partial = run_workflow(workflow)
            self.assertEqual({task["name"]: task["status"] for task in partial["tasks"]},
                             {"east": "succeeded", "west": "cached", "report": "succeeded"})
            report = (project / "build/report.md").read_bytes()
            self.assertIn(b"| Pen | 3 | 37.50 |", report)
            self.assertEqual(run_workflow(workflow, use_cache=False)["status"], "succeeded")
            self.assertEqual((project / "build/report.md").read_bytes(), report)

    def test_benchmark_checks_results_and_rejects_invalid_sizes(self):
        result = measure(rows=20, samples=2)
        self.assertTrue(result["reports_match"])
        self.assertEqual(result["changed_tasks"]["west"], "cached")
        self.assertEqual(len(result["cached_samples"]), 2)
        self.assertTrue(all(result[name + "_seconds"] > 0 for name in ("fresh", "cached", "changed", "forced")))
        json.dumps(result)
        for options in ({"rows": 0}, {"rows": True}, {"samples": 0}, {"samples": 11}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                measure(**options)


if __name__ == "__main__":
    unittest.main()
