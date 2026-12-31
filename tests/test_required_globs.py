import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.request import urlopen

from runledger.dashboard import DashboardServer, public_run
from runledger.diagnose import diagnose_run, render_diagnosis_text
from runledger.doctor import inspect_prerequisites
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow


class RequiredGlobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "workflow.json"

    def workflow(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", *args], capture_output=True, text=True, timeout=30)

    def test_missing_patterns_block_execution_and_are_diagnosable(self):
        (self.root / "data/drafts").mkdir(parents=True)
        (self.root / "data/drafts/a.csv").write_text("draft", encoding="utf-8")
        task = {"argv": [sys.executable, "-c", "open('ran', 'w').close()"],
                "input_globs": ["data/**/*.csv", "other/*.csv"], "input_excludes": ["data/drafts/**"],
                "require_input_globs": True}
        workflow = self.workflow({"report": task})
        doctor = inspect_prerequisites(workflow)
        self.assertEqual(doctor["status"], "issues")
        self.assertEqual([issue["path"] for issue in doctor["issues"]], task["input_globs"])
        self.assertEqual(doctor["warnings"], [])
        preview = preview_workflow(workflow)[0]
        self.assertEqual((preview["status"], preview["reason"], preview["patterns"]),
                         ("blocked", "unmatched_input_globs", task["input_globs"]))
        run = run_workflow(workflow)
        self.assertEqual(run["status"], "failed")
        self.assertFalse((self.root / "ran").exists())
        failure = run["tasks"][0]
        self.assertEqual(failure["failure_kind"], "unmatched_input_globs")
        diagnosis = diagnose_run(run["id"], self.root)
        self.assertEqual(diagnosis["issues"][0]["details"]["patterns"], task["input_globs"])
        self.assertIn("Unmatched patterns", render_diagnosis_text(diagnosis))
        (self.root / "data/a.csv").write_text("a", encoding="utf-8")
        (self.root / "other").mkdir()
        (self.root / "other/b.csv").write_text("b", encoding="utf-8")
        self.assertEqual(inspect_prerequisites(workflow)["status"], "ready")
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")
        self.assertTrue((self.root / "ran").exists())

    def test_generated_and_restored_inputs_satisfy_required_patterns(self):
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('data.csv').write_text('x')"],
                      "outputs": ["data.csv"], "cache": True},
            "report": {"argv": [sys.executable, "-c", "open('report', 'w').write('ok')"], "depends_on": ["build"],
                       "input_globs": ["*.csv"], "require_input_globs": True, "outputs": ["report"], "cache": True},
        })
        self.assertEqual(inspect_prerequisites(workflow)["status"], "ready")
        self.assertEqual(preview_workflow(workflow)[1]["status"], "deferred")
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")
        (self.root / "data.csv").unlink()
        preview = preview_workflow(workflow, restore=True)
        self.assertEqual([task["status"] for task in preview], ["restorable", "cached"])
        self.assertEqual([task["status"] for task in run_workflow(workflow, restore=True)["tasks"]], ["restored", "cached"])

    def test_removal_during_task_is_a_snapshot_change(self):
        (self.root / "data.csv").write_text("x", encoding="utf-8")
        workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('data.csv').unlink()"],
                                       "input_globs": ["*.csv"], "require_input_globs": True}})
        run = run_workflow(workflow)
        self.assertEqual(run["tasks"][0]["failure_kind"], "snapshot_changed")
        self.assertEqual(run["tasks"][0]["snapshot_paths"], ["data.csv"])

    def test_final_check_reports_required_pattern_removed_by_later_task(self):
        (self.root / "receipt.csv").write_text("data", encoding="utf-8")
        workflow = self.workflow({
            "read": {"argv": [sys.executable, "-c", "pass"], "input_globs": ["*.csv"], "require_input_globs": True},
            "remove": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('receipt.csv').unlink()"],
                       "depends_on": ["read"]},
        })
        run = run_workflow(workflow)
        self.assertEqual((run["status"], run["interruption"]), ("interrupted", "fingerprint_unverified"))
        check = run["fingerprint_checks"][0]
        self.assertEqual((check["reason"], check["patterns"], check["paths"]),
                         ("required_input_globs_missing", ["*.csv"], ["receipt.csv"]))
        diagnosis = diagnose_run(run["id"], self.root)
        self.assertEqual(diagnosis["interruption_tasks"][0]["patterns"], ["*.csv"])
        self.assertIn("Unmatched patterns: *.csv", render_diagnosis_text(diagnosis))
        check["patterns"].extend(["../secret", "bad\npath"])
        self.assertEqual(public_run(run)["fingerprint_checks"][0]["patterns"], ["*.csv"])

    def test_empty_patterns_remain_valid_by_default(self):
        workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"], "input_globs": ["*.csv"]}})
        doctor = inspect_prerequisites(workflow)
        self.assertEqual(doctor["status"], "ready")
        self.assertEqual(doctor["warnings"][0]["code"], "input_glob_empty")
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")

    def test_dashboard_plan_shows_missing_patterns_with_or_without_baseline(self):
        (self.root / "data.csv").write_text("x", encoding="utf-8")
        workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"],
                                       "input_globs": ["*.csv"], "require_input_globs": True}})
        baseline = run_workflow(workflow)["id"]
        (self.root / "data.csv").unlink()
        with DashboardServer(("127.0.0.1", 0), workflow) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                for query in ("", "?against=" + baseline):
                    with urlopen(f"http://127.0.0.1:{server.server_port}/api/plan{query}", timeout=5) as response:
                        task = json.load(response)["tasks"][0]
                    self.assertEqual((task["status"], task["reason"], task["patterns"]),
                                     ("blocked", "unmatched_input_globs", ["*.csv"]))
            finally:
                server.shutdown()
                thread.join()

    def test_validation_and_script_scaffolding(self):
        for value in (True, "true", 1, None):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                self.workflow({"a": {"argv": [sys.executable], "require_input_globs": value}})
        (self.root / "task.py").write_text("pass\n", encoding="utf-8")
        self.manifest.unlink()
        result = self.cli("init", str(self.root), "--script", "task.py", "--input-glob", "data/*.csv", "--require-input-globs")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(load_workflow(self.manifest).tasks["run"].require_input_globs)
        result = self.cli("task", "add", str(self.manifest), "second", "--script", "task.py", "--input-glob", "other/*.csv", "--require-input-globs")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(load_workflow(self.manifest).tasks["second"].require_input_globs)
