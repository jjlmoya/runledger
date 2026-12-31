import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.doctor import inspect_prerequisites
from runledger.model import WorkflowError, load_workflow


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "workflow.json"

    def workflow(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "doctor", str(self.manifest), *args],
                              capture_output=True, timeout=10)

    def test_generated_inputs_are_not_missing_and_nothing_runs(self):
        command = [sys.executable, "-c", "open('ran', 'w').close()"]
        workflow = self.workflow({
            "build": {"argv": command, "inputs": ["source"], "outputs": ["build/out"]},
            "report": {"argv": command, "depends_on": ["build"], "inputs": ["build/out"], "outputs": ["report"]},
            "unused": {"argv": ["missing-executable-runledger"]},
        })
        (self.root / "source").write_text("data")
        result = inspect_prerequisites(workflow, ["report"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual([task["name"] for task in result["tasks"]], ["build", "report"])
        self.assertEqual(result["tasks"][1]["inputs"], [{"path": "build/out", "status": "generated", "producer": "build"}])
        self.assertEqual(result["tasks"][0]["outputs"][0]["status"], "creatable")
        self.assertFalse((self.root / "ran").exists())
        self.assertFalse((self.root / ".runledger").exists())
        cli = self.cli("report", "--json")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)

    def test_reports_all_issues_without_exposing_environment(self):
        workflow = self.workflow({"bad": {"argv": ["missing-executable-runledger", "secret-argument"],
                                          "env": {"TOKEN": "secret-value"}, "inputs": ["missing", "folder"],
                                          "outputs": ["existing-dir"]}})
        (self.root / "folder").mkdir()
        (self.root / "existing-dir").mkdir()
        result = inspect_prerequisites(workflow)
        self.assertEqual(result["status"], "issues")
        self.assertEqual({issue["code"] for issue in result["issues"]},
                         {"executable_missing", "input_missing", "input_not_file", "output_not_file"})
        self.assertNotIn("secret", json.dumps(result))
        cli = self.cli("--json")
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertFalse((self.root / ".runledger").exists())

    def test_dependency_can_generate_executable_and_working_directory(self):
        workflow = self.workflow({
            "bootstrap": {"argv": [sys.executable, "-c", "raise RuntimeError('must not run')"],
                          "outputs": ["tools/compiler.exe"]},
            "compile": {"argv": ["./compiler.exe"], "cwd": "tools", "depends_on": ["bootstrap"]},
            "search": {"argv": ["compiler.exe"], "env": {"PATH": "tools"}, "depends_on": ["bootstrap"]},
            "unrelated": {"argv": ["./tools/compiler.exe"]},
        })
        result = inspect_prerequisites(workflow)
        tasks = {task["name"]: task for task in result["tasks"]}
        self.assertEqual(tasks["compile"]["working_directory"], {"status": "generated", "producers": ["bootstrap"]})
        self.assertEqual(tasks["compile"]["executable_producers"], ["bootstrap"])
        self.assertEqual(tasks["search"]["executable_producers"], ["bootstrap"])
        self.assertEqual(result["issues"], [{"task": "unrelated", "code": "executable_missing"}])
        self.assertFalse((self.root / "tools").exists())
        self.assertFalse((self.root / ".runledger").exists())
        cli = self.cli("compile", "search", "--json")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["status"], "ready")

    def test_existing_file_cannot_be_a_generated_working_directory(self):
        (self.root / "tools").write_text("file", encoding="utf-8")
        workflow = self.workflow({
            "bootstrap": {"argv": [sys.executable], "outputs": ["tools/compiler.exe"]},
            "compile": {"argv": [sys.executable], "cwd": "tools", "depends_on": ["bootstrap"]},
        })
        result = inspect_prerequisites(workflow)
        self.assertIn({"task": "compile", "code": "working_directory_not_directory", "path": "tools"}, result["issues"])
        self.assertIn({"task": "bootstrap", "code": "output_parent_not_directory", "path": "tools/compiler.exe"},
                      result["issues"])

    def test_empty_globs_warn_without_blocking_and_respect_exclusions_and_generated_files(self):
        (self.root / "receipts/drafts").mkdir(parents=True)
        (self.root / "receipts/drafts/draft.csv").write_text("draft", encoding="utf-8")
        workflow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "raise RuntimeError('must not run')"], "outputs": ["build/data.csv"]},
            "report": {"argv": [sys.executable], "depends_on": ["build"],
                       "input_globs": ["build/*.csv", "receipts/**/*.csv", "typo/*.csv"],
                       "input_excludes": ["receipts/drafts/**"]},
        })
        result = inspect_prerequisites(workflow, ["report"], hints=True, language="en")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["issues"], [])
        self.assertEqual([item["path"] for item in result["warnings"]], ["receipts/**/*.csv", "typo/*.csv"])
        self.assertTrue(all(item["code"] == "input_glob_empty" and "exclusions" in item["hint"] for item in result["warnings"]))
        self.assertEqual(result["tasks"][1]["inputs"], [{"path": "build/data.csv", "status": "generated", "producer": "build"}])
        cli = self.cli("report", "--hints", "--language", "en", "--json")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertIn("Warnings", self.cli("report", "--language", "en").stdout.decode())
        self.assertFalse((self.root / ".runledger").exists())
        (self.root / "receipts/live.csv").write_text("live", encoding="utf-8")
        self.assertEqual([item["path"] for item in inspect_prerequisites(workflow)["warnings"]], ["typo/*.csv"])

    def test_invalid_workflow_and_unknown_target_are_invocation_errors(self):
        self.workflow({"a": {"argv": [sys.executable, "-c", "pass"]}})
        self.assertEqual(self.cli("unknown", "--json").returncode, 2)
        with self.assertRaises(WorkflowError):
            inspect_prerequisites(load_workflow(self.manifest), ["unknown"])
        self.manifest.write_text("{}")
        self.assertEqual(self.cli().returncode, 2)

    def test_optional_hints_are_localized_and_do_not_expose_values(self):
        workflow = self.workflow({"build": {"argv": ["missing-executable-runledger", "private-argument"],
                                          "inputs": ["missing"], "pass_env": ["RUNLEDGER_TEST_MISSING_TOKEN"]}})
        plain = inspect_prerequisites(workflow)
        self.assertTrue(all("hint" not in issue for issue in plain["issues"]))
        english = inspect_prerequisites(workflow, hints=True, language="en")
        spanish = inspect_prerequisites(workflow, hints=True, language="es")
        self.assertEqual([i["code"] for i in english["issues"]], [i["code"] for i in plain["issues"]])
        self.assertTrue(all(a["hint"] != b["hint"] for a, b in zip(english["issues"], spanish["issues"])))
        self.assertNotIn("private-argument", json.dumps(english))
        cli = self.cli("--hints", "--language", "en", "--json")
        self.assertEqual(cli.returncode, 1, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), english)
        text = self.cli("--hints", "--language", "en").stdout.decode("utf-8")
        self.assertIn("Prerequisite issues found", text)
        self.assertIn("Create the input file", text)
        with self.assertRaises(ValueError):
            inspect_prerequisites(workflow, language="fr")

    def test_text_output_is_utf8_with_legacy_console_encoding(self):
        self.workflow({"build": {"argv": [sys.executable], "inputs": ["café.txt"]}})
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        result = subprocess.run([sys.executable, "-m", "runledger", "doctor", str(self.manifest),
                                 "--hints", "--language", "en"], env=env, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("café.txt", result.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
