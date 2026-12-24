import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.preview import preview_workflow


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "read": {"argv": [sys.executable, "-c", "open('report', 'w').write(open('out').read())"],
                     "depends_on": ["build"], "inputs": ["out"], "outputs": ["report"], "cache": True},
            "independent": {"argv": [sys.executable, "-c", "pass"], "inputs": ["missing"]},
        }}))
        self.workflow = load_workflow(manifest)

    def test_preview_never_executes_or_creates_state(self):
        result = preview_workflow(self.workflow)
        self.assertEqual([task["status"] for task in result], ["execute", "deferred", "blocked"])
        self.assertFalse((self.root / ".runledger").exists())
        self.assertFalse((self.root / "out").exists())

    def test_cli_reports_blocked_inputs(self):
        result = subprocess.run(
            [sys.executable, "-m", "runledger", "preview", str(self.root / "flow.json"), "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)[-1]["status"], "blocked")

    def test_missing_executable_is_blocked_without_creating_state(self):
        manifest = self.root / "missing.json"
        manifest.write_text(json.dumps({"tasks": {
            "missing": {"argv": [str(self.root / "missing-program")]}
        }}))
        result = preview_workflow(load_workflow(manifest))
        self.assertEqual(result[0]["status"], "blocked")
        self.assertEqual(result[0]["reason"], "unavailable_executable")
        self.assertFalse((self.root / ".runledger").exists())

    def test_preview_predicts_hits_and_defers_dirty_dependencies(self):
        run_workflow(self.workflow, ["read"])
        result = preview_workflow(self.workflow, ["read"])
        self.assertEqual([task["status"] for task in result], ["cached", "cached"])
        (self.root / "out").write_text("changed")
        result = preview_workflow(self.workflow, ["read"])
        self.assertEqual([task["status"] for task in result], ["execute", "deferred"])
        self.assertEqual(result[0]["reason"], "changed_outputs")


if __name__ == "__main__":
    unittest.main()
