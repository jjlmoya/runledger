import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

from runledger.engine import run_workflow
from runledger.junit import render_junit, render_junit_record
from runledger.model import WorkflowError, load_workflow


class JUnitTests(unittest.TestCase):
    def test_real_failure_and_skipped_tasks_are_exported_without_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            manifest = root / "flow.json"
            manifest.write_text(json.dumps({"tasks": {
                "fail": {"argv": [sys.executable, "-c", "print('log-secret'); raise SystemExit(4)", "argument-secret"],
                         "env": {"TOKEN": "env-secret"}},
                "blocked": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
            }}))
            record = run_workflow(load_workflow(manifest))
            report = render_junit(record["id"], root)
            suite = ET.fromstring(report).find("testsuite")
            self.assertEqual(suite.get("tests"), "2")
            self.assertEqual(suite.get("failures"), "1")
            self.assertEqual(suite.get("skipped"), "1")
            self.assertIsNotNone(suite.find("./testcase[@name='fail']/failure"))
            self.assertIsNotNone(suite.find("./testcase[@name='blocked']/skipped"))
            for secret in ("log-secret", "argument-secret", "env-secret", "TOKEN", str(root)):
                self.assertNotIn(secret, report)
            cli = subprocess.run([sys.executable, "-m", "runledger", "report", record["id"], "--root", str(root),
                                  "--junit"], env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            self.assertEqual(cli.stdout.decode("utf-8"), report)
            conflict = subprocess.run([sys.executable, "-m", "runledger", "report", record["id"], "--root",
                                       str(root), "--junit", "--html"], capture_output=True)
            self.assertEqual(conflict.returncode, 2)

    def test_reuse_interruption_and_missing_results(self):
        record = {"id": "a" * 32, "status": "interrupted", "planned_tasks": ["cached", "stopped", "later"],
                  "tasks": [{"name": "cached", "status": "cached", "elapsed_seconds": 0.1},
                            {"name": "stopped", "status": "interrupted", "elapsed_seconds": 1}]}
        suite = ET.fromstring(render_junit_record(record)).find("testsuite")
        self.assertEqual(suite.get("errors"), "1")
        self.assertEqual(suite.get("skipped"), "1")
        self.assertEqual(suite.find("./testcase[@name='cached']").get("time"), "0.100000")
        self.assertIsNotNone(suite.find("./testcase[@name='stopped']/error"))
        record["tasks"] = [{"name": "cached", "status": "cached"}]
        record["planned_tasks"] = ["cached"]
        suite = ET.fromstring(render_junit_record(record)).find("testsuite")
        self.assertIsNotNone(suite.find("./testcase[@name='__run__']/error"))

    def test_xml_escaping_invalid_values_and_running_records(self):
        record = {"status": "succeeded", "tasks": [
            {"name": 'a<&"\x00', "status": "succeeded", "elapsed_seconds": float("nan")}]}
        case = ET.fromstring(render_junit_record(record)).find("./testsuite/testcase")
        self.assertEqual(case.get("name"), 'a<&"\ufffd')
        self.assertEqual(case.get("time"), "0")
        with self.assertRaises(WorkflowError):
            render_junit_record({"status": "running", "tasks": []})
        record["planned_tasks"] = ["duplicate", "duplicate"]
        with self.assertRaises(WorkflowError):
            render_junit_record(record)
