import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from link_support import symlink
from runledger.impact import analyze_impact
from runledger.model import WorkflowError, load_workflow


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.manifest.write_text(json.dumps({"tasks": {
            "source": {"argv": ["never-run"], "inputs": ["data.csv"], "outputs": ["build/data"]},
            "left": {"argv": ["never-run"], "depends_on": ["source"], "inputs": ["build/data"]},
            "right": {"argv": ["never-run"], "depends_on": ["source"]},
            "finish": {"argv": ["never-run"], "depends_on": ["left", "right"]},
            "other": {"argv": ["never-run"], "inputs": ["other.txt"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(self.manifest)

    def test_follows_dependencies_and_limits_to_targets(self):
        result = analyze_impact(self.workflow, ["data.csv", "other.txt", "unused"], ["finish"])
        self.assertEqual([task["name"] for task in result["tasks"]], ["source", "left", "right", "finish"])
        self.assertEqual(result["tasks"][0]["inputs"], ["data.csv"])
        self.assertEqual(result["tasks"][-1]["dependencies"], ["left", "right"])
        self.assertEqual(result["unmatched"], ["other.txt", "unused"])
        self.assertFalse((self.root / ".runledger").exists())
        self.assertFalse((self.root / "build").exists())

    def test_changed_output_affects_producer_and_consumers(self):
        result = analyze_impact(self.workflow, ["build/data", "build/data"])
        self.assertEqual(result["paths"], ["build/data"])
        self.assertEqual(result["tasks"][0]["outputs"], ["build/data"])
        self.assertEqual(result["tasks"][1]["inputs"], ["build/data"])
        self.assertEqual(result["unmatched"], [])

    def test_resolves_internal_aliases_and_rejects_unsafe_paths(self):
        (self.root / "data.csv").write_text("data", encoding="utf-8")
        symlink(self.root / "alias.csv", self.root / "data.csv")
        result = analyze_impact(self.workflow, ["alias.csv", "data.csv"])
        self.assertEqual(result["paths"], ["alias.csv"])
        self.assertEqual(result["tasks"][0]["inputs"], ["data.csv"])
        for path in ("../outside", ".runledger/lock", "/absolute"):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                analyze_impact(self.workflow, [path])
        with self.assertRaises(WorkflowError):
            analyze_impact(self.workflow, ["data.csv"], ["missing"])

    def test_cli_json_and_human_output(self):
        command = [sys.executable, "-m", "runledger", "impact", str(self.manifest), "data.csv", "--target", "left"]
        result = subprocess.run(command + ["--json"], capture_output=True, text=True, check=True)
        self.assertEqual([task["name"] for task in json.loads(result.stdout)["tasks"]], ["source", "left"])
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("left: depende de source", result.stdout)
        invalid = subprocess.run(command[:5] + ["../outside"], capture_output=True, text=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertFalse((self.root / ".runledger").exists())


if __name__ == "__main__":
    unittest.main()
