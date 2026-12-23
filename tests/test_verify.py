import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.verify import verify_run


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_tasks(self, tasks):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": tasks}))
        return run_workflow(load_workflow(manifest))

    def test_detects_changed_and_missing_outputs(self):
        result = self.run_tasks({
            "write": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
        })
        self.assertEqual(verify_run(result["id"], self.root)["status"], "verified")
        (self.root / "out").write_text("different")
        changed = verify_run(result["id"], self.root)
        self.assertEqual(changed["status"], "changed")
        self.assertEqual(changed["files"][0]["status"], "changed")
        (self.root / "out").unlink()
        self.assertEqual(verify_run(result["id"], self.root)["files"][0]["status"], "missing")

    @unittest.skipIf(os.name == "nt", "Permisos POSIX")
    def test_detects_permission_changes(self):
        result = self.run_tasks({
            "write": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"]},
        })
        output = self.root / "out"
        output.chmod((output.stat().st_mode & 0o777) ^ 0o100)
        report = verify_run(result["id"], self.root)
        self.assertEqual(report["status"], "changed")
        self.assertNotEqual(report["files"][0]["expected_mode"], report["files"][0]["actual_mode"])

    def test_failed_run_is_incomplete(self):
        result = self.run_tasks({"fail": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]}})
        self.assertEqual(verify_run(result["id"], self.root)["status"], "incomplete")

    def test_run_without_outputs_is_reported(self):
        result = self.run_tasks({"noop": {"argv": [sys.executable, "-c", "pass"]}})
        self.assertEqual(verify_run(result["id"], self.root)["status"], "no_outputs")


if __name__ == "__main__":
    unittest.main()
