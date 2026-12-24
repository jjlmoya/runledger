import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.storage import history, show_run


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"

    def workflow(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def test_runs_dependencies_and_records_logs(self):
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('ok'); print('built')"],
                      "outputs": ["out"]},
            "read": {"argv": [sys.executable, "-c", "from pathlib import Path; print(Path('out').read_text())"],
                     "depends_on": ["build"], "inputs": ["out"]},
        })
        result = run_workflow(workflow, ["read"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual([task["name"] for task in result["tasks"]], ["build", "read"])
        log = self.root / ".runledger" / "runs" / result["id"] / "read.stdout"
        self.assertEqual(log.read_text().strip(), "ok")
        self.assertEqual(show_run(result["id"][:8], self.root), result)
        self.assertEqual(history(self.root), [result])

    def test_cache_checks_inputs_and_current_outputs(self):
        (self.root / "source").write_text("one")
        workflow = self.workflow({
            "build": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
                "inputs": ["source"], "outputs": ["out"], "cache": True,
            }
        })
        first = run_workflow(workflow)["tasks"][0]
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(first["cache"]["reason"], "missing_entry")
        cached = run_workflow(workflow)["tasks"][0]
        self.assertEqual(cached["status"], "cached")
        self.assertEqual(cached["cache"]["reason"], "hit")
        (self.root / "out").write_text("tampered")
        repaired = run_workflow(workflow)["tasks"][0]
        self.assertEqual(repaired["status"], "succeeded")
        self.assertEqual(repaired["cache"], {"reason": "changed_outputs", "paths": ["out"]})
        (self.root / "source").write_text("two")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "two")
        forced = run_workflow(workflow, use_cache=False)["tasks"][0]
        self.assertEqual(forced["status"], "succeeded")
        self.assertEqual(forced["cache"]["reason"], "forced")

    def test_failure_stops_dependents_and_preserves_stderr(self):
        workflow = self.workflow({
            "fail": {"argv": [sys.executable, "-c", "import sys; print('problem', file=sys.stderr); sys.exit(7)"]},
            "later": {"argv": [sys.executable, "-c", "raise Exception()"], "depends_on": ["fail"]},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["returncode"], 7)
        stderr = self.root / ".runledger" / "runs" / result["id"] / "fail.stderr"
        self.assertIn("problem", stderr.read_text())

    def test_missing_input_or_output_fails(self):
        for fields in ({"inputs": ["missing"]}, {"outputs": ["missing"]}):
            with self.subTest(fields=fields):
                workflow = self.workflow({"a": {"argv": [sys.executable, "-c", "pass"], **fields}})
                result = run_workflow(workflow)
                self.assertEqual(result["status"], "failed")
                self.assertIn("ausente", result["tasks"][0]["error"])

    def test_input_changes_during_execution_are_not_cached(self):
        (self.root / "source").write_text("before")
        workflow = self.workflow({
            "build": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('source').write_text('after'); Path('out').write_text('result')"],
                "inputs": ["source"], "outputs": ["out"], "cache": True,
            }
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        task = result["tasks"][0]
        self.assertIn("inputs", task["snapshot_changes"])
        self.assertIn("cambiaron", task["error"])
        self.assertFalse(list((self.root / ".runledger" / "cache").glob("*.json")))
        self.assertEqual((self.root / "out").read_text(), "result")

    def test_timeout_is_recorded(self):
        workflow = self.workflow({
            "slow": {"argv": [sys.executable, "-c", "import time; time.sleep(2)", "secret-argument"], "timeout": 0.1},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertIn("Tiempo límite agotado", result["tasks"][0]["error"])
        self.assertIn("0.1 s", result["tasks"][0]["error"])
        self.assertNotIn("secret-argument", result["tasks"][0]["error"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest)],
                             capture_output=True, text=True)
        self.assertEqual(cli.returncode, 1)
        self.assertNotIn("secret-argument", cli.stdout + cli.stderr)

    def test_arguments_are_passed_without_a_shell(self):
        workflow = self.workflow({
            "echo": {"argv": [sys.executable, "-c", "import sys; print(sys.argv[1])", "$(touch injected)"]},
        })
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "succeeded")
        self.assertFalse((self.root / "injected").exists())


if __name__ == "__main__":
    unittest.main()
