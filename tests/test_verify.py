import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.storage import write_json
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

    def test_inconsistent_success_records_cannot_verify(self):
        result = self.run_tasks({
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"], "outputs": ["out"]},
            "finish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        })
        path = self.root / ".runledger" / "runs" / result["id"] / "record.json"
        damaged = json.loads(json.dumps(result))
        damaged["tasks"][0]["outputs"] = {}
        damaged["tasks"][0]["output_modes"] = {}
        write_json(path, damaged)
        report = verify_run(result["id"], self.root)
        self.assertEqual(report["status"], "unverifiable")
        self.assertIn({"code": "output_mismatch", "task": "build"}, report["record_issues"])
        damaged = json.loads(json.dumps(result))
        damaged["tasks"].pop()
        write_json(path, damaged)
        report = verify_run(result["id"], self.root)
        self.assertEqual(report["status"], "unverifiable")
        self.assertIn({"code": "plan_mismatch"}, report["record_issues"])
        damaged = json.loads(json.dumps(result))
        damaged["tasks"][1]["status"] = "failed"
        write_json(path, damaged)
        report = verify_run(result["id"], self.root)
        self.assertEqual(report["status"], "unverifiable")
        self.assertIn({"code": "invalid_task_status", "task": "finish"}, report["record_issues"])
        damaged = json.loads(json.dumps(result))
        damaged["tasks"].append(damaged["tasks"][0])
        write_json(path, damaged)
        self.assertIn({"code": "invalid_tasks"}, verify_run(result["id"], self.root)["record_issues"])

    def test_optional_input_verification_detects_changes_and_missing_files(self):
        source = self.root / "source"
        source.write_text("before")
        result = self.run_tasks({"build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                                           "inputs": ["source"], "outputs": ["out"]}})
        report = verify_run(result["id"], self.root, inputs=True)
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["inputs"][0]["status"], "match")
        source.write_text("after")
        self.assertEqual(verify_run(result["id"], self.root)["status"], "verified")
        report = verify_run(result["id"], self.root, inputs=True)
        self.assertEqual(report["status"], "changed")
        self.assertEqual(report["inputs"][0]["status"], "changed")
        source.unlink()
        self.assertEqual(verify_run(result["id"], self.root, inputs=True)["inputs"][0]["status"], "missing")

    def test_input_verification_rejects_missing_or_unsafe_provenance(self):
        result = self.run_tasks({"build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                                           "outputs": ["out"]}})
        path = self.root / ".runledger" / "runs" / result["id"] / "record.json"
        provenance = result["tasks"][0]["provenance"]
        provenance["inputs"] = {"../outside": "a" * 64}
        provenance["input_modes"] = {"../outside": 0o644}
        path.write_text(json.dumps(result))
        report = verify_run(result["id"], self.root, inputs=True)
        self.assertEqual(report["status"], "changed")
        self.assertEqual(report["inputs"][0]["status"], "unreadable")
        del result["tasks"][0]["provenance"]
        path.write_text(json.dumps(result))
        report = verify_run(result["id"], self.root, inputs=True)
        self.assertEqual(report["status"], "unverifiable")
        self.assertEqual(report["unavailable_inputs"], ["build"])

    @unittest.skipIf(os.name == "nt", "Permisos POSIX")
    def test_input_verification_checks_permissions(self):
        source = self.root / "source"
        source.write_text("input")
        result = self.run_tasks({"build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                                           "inputs": ["source"], "outputs": ["out"]}})
        source.chmod((source.stat().st_mode & 0o777) ^ 0o100)
        report = verify_run(result["id"], self.root, inputs=True)
        self.assertEqual(report["status"], "changed")
        self.assertNotEqual(report["inputs"][0]["expected_mode"], report["inputs"][0]["actual_mode"])


if __name__ == "__main__":
    unittest.main()
