import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from runledger.compare import compare_runs
from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.storage import write_json


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "flow.json"
        (self.root / "source").write_text("one")
        self.tasks = {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
            "inputs": ["source"], "outputs": ["out"], "env": {"TOKEN": "secret-one"},
        }}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps({"tasks": self.tasks}))

    def run_flow(self):
        return run_workflow(load_workflow(self.manifest))

    def test_reports_changed_inputs_and_environment_without_values(self):
        first = self.run_flow()
        (self.root / "source").write_text("two")
        self.tasks["build"]["env"]["TOKEN"] = "secret-two"
        self.save()
        second = self.run_flow()
        report = compare_runs(first["id"], second["id"], self.root)
        task = report["tasks"][0]
        self.assertEqual(task["change"], "changed")
        self.assertIn("environment", task["fields"])
        self.assertEqual(task["paths"]["inputs"], ["source"])
        self.assertEqual(task["paths"]["outputs"], ["out"])
        self.assertTrue(report["workflow"]["changed"])
        self.assertNotIn("secret-one", json.dumps(report))
        self.assertNotIn("secret-two", json.dumps(report))

    def test_cli_json_diff(self):
        first = self.run_flow()
        second = self.run_flow()
        result = subprocess.run(
            [sys.executable, "-m", "runledger", "diff", first["id"], second["id"],
             "--root", str(self.root), "--json"], capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["tasks"][0]["change"], "unchanged")

    def test_added_removed_and_legacy_provenance(self):
        first = self.run_flow()
        self.tasks["other"] = {"argv": [sys.executable, "-c", "pass"]}
        self.save()
        second = self.run_flow()
        report = compare_runs(first["id"], second["id"], self.root)
        self.assertEqual(report["tasks"][1]["change"], "added")
        self.assertEqual(compare_runs(second["id"], first["id"], self.root)["tasks"][1]["change"], "removed")
        record_path = self.root / ".runledger" / "runs" / first["id"] / "record.json"
        del first["tasks"][0]["provenance"]
        write_json(record_path, first)
        task = compare_runs(first["id"], first["id"], self.root)["tasks"][0]
        self.assertEqual(task["change"], "unknown")
        self.assertEqual(task["provenance_unavailable"], ["before", "after"])


if __name__ == "__main__":
    unittest.main()
