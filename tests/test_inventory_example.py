import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.verify import verify_run


class InventoryExampleTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "inventory"
        example = Path(__file__).resolve().parents[1] / "examples" / "inventory"
        shutil.copytree(example, self.root, ignore=shutil.ignore_patterns("build", ".runledger", "__pycache__"))
        manifest = self.root / "workflow.json"
        config = json.loads(manifest.read_text(encoding="utf-8"))
        for task in config["tasks"].values():
            task["argv"][0] = sys.executable
        manifest.write_text(json.dumps(config), encoding="utf-8")
        self.workflow = load_workflow(manifest)

    def statuses(self, result):
        return [task["status"] for task in result["tasks"]]

    def stock(self):
        return json.loads((self.root / "build/stock.json").read_text(encoding="utf-8"))

    def test_receipts_and_drafts_follow_the_documented_cache_behavior(self):
        first = run_workflow(self.workflow, ["report"])
        self.assertEqual(self.statuses(first), ["succeeded", "succeeded"])
        self.assertEqual(self.stock(), [
            {"warehouse": "North", "sku": "NOTEBOOK", "units": 9},
            {"warehouse": "North", "sku": "PENCIL", "units": 20},
            {"warehouse": "South", "sku": "NOTEBOOK", "units": 8},
            {"warehouse": "South", "sku": "PENCIL", "units": 15},
        ])
        self.assertIn("| North | NOTEBOOK | 9 |", (self.root / "build/report.md").read_text())
        self.assertEqual(self.statuses(run_workflow(self.workflow, ["report"])), ["cached", "cached"])
        (self.root / "receipts/drafts/unapproved.csv").write_text("invalid draft\n", encoding="utf-8")
        self.assertEqual(self.statuses(run_workflow(self.workflow, ["report"])), ["cached", "cached"])
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "verified")
        new_receipt = self.root / "receipts/day-03.csv"
        new_receipt.write_text("warehouse,sku,units\nNorth,NOTEBOOK,4\n", encoding="utf-8")
        self.assertEqual(self.statuses(run_workflow(self.workflow, ["report"])), ["succeeded", "succeeded"])
        self.assertEqual(self.stock()[0]["units"], 13)
        new_receipt.unlink()
        self.assertEqual(self.statuses(run_workflow(self.workflow, ["report"])), ["succeeded", "succeeded"])
        self.assertEqual(self.stock()[0]["units"], 9)

    def test_invalid_receipt_stops_the_report(self):
        (self.root / "receipts/broken.csv").write_text("wrong,columns\na,b\n", encoding="utf-8")
        result = run_workflow(self.workflow, ["report"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.statuses(result), ["failed"])
        self.assertFalse((self.root / "build/report.md").exists())
