import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.diagnose import diagnose_record, diagnose_run, render_diagnosis, render_diagnosis_text
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow


class DiagnoseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def workflow(self, tasks):
        path = self.root / "flow.json"
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(path)

    def test_parallel_failure_causes_follow_recorded_dependencies(self):
        fail = [sys.executable, "-c", "raise SystemExit(7)"]
        ok = [sys.executable, "-c", "pass"]
        flow = self.workflow({
            "a": {"argv": fail}, "b": {"argv": fail},
            "middle": {"argv": ok, "depends_on": ["a"]},
            "end": {"argv": ok, "depends_on": ["middle", "b"]},
            "independent": {"argv": ok},
        })
        record = run_workflow(flow, jobs=3, keep_going=True)
        result = diagnose_run(record["id"], self.root)
        issues = {item["name"]: item for item in result["issues"]}
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["plan_recorded"])
        self.assertNotIn("independent", issues)
        self.assertEqual(issues["a"]["failure_kind"], "exit_code")
        self.assertEqual(issues["a"]["returncode"], 7)
        self.assertEqual(issues["middle"]["causes"], ["a"])
        self.assertEqual(issues["end"]["causes"], ["a", "b"])
        self.assertFalse(issues["end"]["causes_unresolved"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "diagnose", record["id"],
                              "--root", str(self.root), "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), result)
        markdown = subprocess.run([sys.executable, "-m", "runledger", "diagnose", record["id"],
                                   "--root", str(self.root), "--markdown", "--language", "en"],
                                  capture_output=True, check=True)
        self.assertEqual(markdown.stdout.decode(), render_diagnosis(result, language="en"))
        self.assertIn("| `end` | Skipped | Causes a, b |", markdown.stdout.decode())
        self.assertIn("Diagnóstico de Runledger", render_diagnosis(result))

    def test_fail_fast_distinguishes_unrecorded_from_skipped(self):
        flow = self.workflow({"first": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]},
                              "next": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["first"]},
                              "last": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["next"]},
                              "independent": {"argv": [sys.executable, "-c", "pass"]}})
        record = run_workflow(flow)
        result = diagnose_record(record)
        issues = result["issues"]
        self.assertEqual([item["status"] for item in issues], ["failed", "not_recorded", "not_recorded", "not_recorded"])
        self.assertNotIn("causes", issues[1])
        self.assertEqual(issues[1]["prerequisite_failures"], ["first"])
        self.assertEqual(issues[2]["prerequisite_failures"], ["first"])
        self.assertEqual(issues[3]["prerequisite_failures"], [])
        self.assertFalse(issues[3]["prerequisites_unresolved"])
        self.assertIn("Failed or interrupted prerequisites first", render_diagnosis(result, language="en"))
        cli = subprocess.run([sys.executable, "-m", "runledger", "diagnose", record["id"],
                              "--root", str(self.root), "--language", "es"], capture_output=True, check=True)
        self.assertIn(b"requisitos previos fallidos o interrumpidos: first", cli.stdout)

    def test_english_terminal_diagnosis_includes_local_details_and_causes(self):
        flow = self.workflow({
            "build": {"argv": [sys.executable, "-c", "pass"], "cwd": "missing"},
            "publish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        })
        record = run_workflow(flow, jobs=2, keep_going=True)
        result = diagnose_record(record)
        cli = subprocess.run([sys.executable, "-m", "runledger", "diagnose", record["id"],
                              "--root", str(self.root), "--language", "en"], capture_output=True, check=True)
        text = cli.stdout.decode("utf-8")
        self.assertEqual(text, render_diagnosis_text(result))
        self.assertIn("Working directory unavailable", text)
        self.assertIn("Missing working directory: missing", text)
        self.assertIn("Check that cwd exists", text)
        self.assertIn("Skipped · Causes: build", text)
        self.assertNotIn("Ejecución", text)
        self.assertNotIn(str(self.root), text)

    def test_markdown_suggests_safe_checks_for_each_distinct_cause(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [
                      {"name": "first", "status": "failed", "failure_kind": "missing_environment",
                       "failure_details": {"variables": ["SECRET_TOKEN"]}},
                      {"name": "second", "status": "failed", "failure_kind": "missing_environment"},
                      {"name": "third", "status": "failed", "failure_kind": "timeout", "error": "private error"},
                  ]}
        result = diagnose_record(record)
        english = render_diagnosis(result, language="en")
        spanish = render_diagnosis(result, language="es")
        self.assertIn("### Suggested checks", english)
        self.assertEqual(english.count("Check the task's pass_env variables."), 1)
        self.assertIn("Review inputs and dependencies", english)
        self.assertIn("Review the task time limit", english)
        self.assertIn("### Comprobaciones sugeridas", spanish)
        self.assertIn("Comprueba las variables declaradas en pass_env", spanish)
        for secret in ("SECRET_TOKEN", "private error"):
            self.assertNotIn(secret, english)
            self.assertNotIn(secret, spanish)
        empty = diagnose_record({"id": "a" * 32, "status": "succeeded", "tasks": []})
        self.assertNotIn("Suggested checks", render_diagnosis(empty, language="en"))

    def test_english_terminal_diagnosis_explains_final_checks(self):
        result = diagnose_record({"id": "a" * 32, "status": "interrupted", "tasks": [],
            "interruption": "fingerprint_unverified", "fingerprint_checks": [
                {"name": "build", "reason": "working_directory_unavailable", "directory_status": "not_directory",
                 "directory": "src"},
                {"name": "report", "reason": "missing_environment", "variables": ["API_TOKEN"]},
            ]})
        text = render_diagnosis_text(result)
        self.assertIn("Run interruption: Final task fingerprints could not be verified", text)
        self.assertIn("Not a working directory: src", text)
        self.assertIn("Missing variables: API_TOKEN", text)

    def test_run_level_interruption_is_explained_without_sharing_local_paths(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [{"name": "build", "status": "succeeded", "outputs": {}}],
                  "fingerprint_checks": [{"name": "build", "paths": ["private.csv", "../secret", "bad\npath"]}]}
        result = diagnose_record(record)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["interruption"], "fingerprint_unverified")
        self.assertEqual(result["interruption_tasks"], [{"name": "build", "paths": ["private.csv"]}])
        markdown = render_diagnosis(result, language="en")
        self.assertIn("Final task fingerprints could not be verified", markdown)
        self.assertNotIn("No recorded issues", markdown)
        self.assertNotIn("private.csv", markdown)

    def test_unrecorded_prerequisites_handle_cycles_and_missing_links(self):
        record = {"id": "a" * 32, "status": "failed", "planned_tasks": ["failed", "a", "b"],
                  "tasks": [{"name": "failed", "status": "failed", "returncode": 1}],
                  "task_dependencies": {"failed": [], "a": ["b", "failed", "missing"], "b": ["a"]}}
        issues = diagnose_record(record)["issues"]
        self.assertEqual(issues[1]["prerequisite_failures"], ["failed"])
        self.assertTrue(issues[1]["prerequisites_unresolved"])
        self.assertTrue(issues[2]["prerequisites_unresolved"])
        del record["task_dependencies"]
        self.assertNotIn("prerequisite_failures", diagnose_record(record)["issues"][1])

    def test_long_chains_reuse_causes_for_skipped_and_unrecorded_tasks(self):
        names = [f"task{i}" for i in range(5000)]
        first = {"name": names[0], "status": "failed", "returncode": 1}
        graph = {name: [names[i - 1]] if i else [] for i, name in enumerate(names)}
        skipped = [first, *({"name": names[i], "status": "skipped", "blocked_by": [names[i - 1]]}
                             for i in range(1, len(names)))]
        record = {"id": "a" * 32, "status": "failed", "planned_tasks": names,
                  "task_dependencies": graph, "tasks": skipped}
        result = diagnose_record(record)
        self.assertEqual(result["issues"][-1]["causes"], [names[0]])
        self.assertFalse(result["issues"][-1]["causes_unresolved"])
        result = diagnose_record({**record, "tasks": [first]})
        self.assertEqual(result["issues"][-1]["prerequisite_failures"], [names[0]])
        self.assertFalse(result["issues"][-1]["prerequisites_unresolved"])

    def test_final_missing_environment_is_local_and_validated(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [{"name": "build", "status": "succeeded", "outputs": {}}],
                  "fingerprint_checks": [{"name": "build", "reason": "missing_environment",
                                          "variables": ["API_TOKEN", "bad=value", "bad\nname"]}]}
        result = diagnose_record(record)
        self.assertEqual(result["interruption_tasks"], [{"name": "build", "paths": [],
                         "reason": "missing_environment", "variables": ["API_TOKEN"]}])
        self.assertNotIn("API_TOKEN", render_diagnosis(result, language="en"))

    def test_final_dependency_details_are_validated(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [{"name": "build", "status": "succeeded", "outputs": {}}],
                  "fingerprint_checks": [{"name": "build", "reason": "dependency_unverifiable",
                                          "dependencies": ["prepare", "bad/name", "bad\nname"]}]}
        result = diagnose_record(record)
        self.assertEqual(result["interruption_tasks"], [{"name": "build", "paths": [],
                         "reason": "dependency_unverifiable", "dependencies": ["prepare"]}])
        self.assertNotIn("prepare", render_diagnosis(result, language="en"))

    def test_final_file_and_directory_details_are_local_and_validated(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [{"name": "build", "status": "succeeded", "outputs": {}}],
                  "fingerprint_checks": [
                      {"name": "build", "reason": "snapshot_unavailable", "files": [
                          {"path": "source", "code": "input_missing"}, {"path": "../secret", "code": "input_missing"}]},
                      {"name": "report", "reason": "working_directory_unavailable", "directory_status": "missing",
                       "directory": "work"},
                      {"name": "unsafe", "reason": "working_directory_unavailable", "directory_status": "bad",
                       "directory": "../secret"}]}
        result = diagnose_record(record)
        tasks = result["interruption_tasks"]
        self.assertEqual(tasks[0]["files"], [{"path": "source", "code": "input_missing"}])
        self.assertEqual((tasks[1]["directory_status"], tasks[1]["directory"]), ("missing", "work"))
        self.assertNotIn("directory", tasks[2])
        self.assertNotIn("directory_status", tasks[2])
        self.assertNotIn("source", render_diagnosis(result, language="en"))

    def test_final_executable_details_reject_paths(self):
        record = {"id": "a" * 32, "status": "interrupted", "interruption": "fingerprint_unverified",
                  "tasks": [{"name": "build", "status": "succeeded", "outputs": {}}],
                  "fingerprint_checks": [{"name": "build", "reason": "unavailable_executable", "executable": "python.exe"},
                                         {"name": "other", "reason": "unavailable_executable", "executable": "/private/tool"}]}
        tasks = diagnose_record(record)["interruption_tasks"]
        self.assertEqual(tasks[0]["executable"], "python.exe")
        self.assertNotIn("executable", tasks[1])

    def test_failed_executable_details_reject_paths(self):
        record = {"id": "a" * 32, "status": "failed", "tasks": [
            {"name": "build", "status": "failed", "failure_kind": "unavailable_executable",
             "failure_details": {"executable": "/private/tool"}},
        ]}
        self.assertNotIn("details", diagnose_record(record)["issues"][0])

    def test_timeout_and_missing_environment_are_structured(self):
        flow = self.workflow({
            "timeout": {"argv": [sys.executable, "-c", "import time; time.sleep(5)"], "timeout": 0.1},
            "environment": {"argv": [sys.executable, "-c", "pass"],
                            "pass_env": ["RUNLEDGER_DIAGNOSE_TEST_MISSING_824"]},
        })
        record = run_workflow(flow, keep_going=True)
        kinds = {item["name"]: item["failure_kind"] for item in diagnose_record(record)["issues"]}
        self.assertEqual(kinds, {"timeout": "timeout", "environment": "missing_environment"})
        issues = {item["name"]: item for item in diagnose_record(record)["issues"]}
        self.assertEqual(issues["environment"]["details"]["variables"], ["RUNLEDGER_DIAGNOSE_TEST_MISSING_824"])

    def test_deadline_missing_file_and_changed_snapshot(self):
        (self.root / "input.txt").write_text("before", encoding="utf-8")
        flow = self.workflow({
            "deadline": {"argv": [sys.executable, "-c", "import time; time.sleep(5)"], "total_timeout": 0.1},
            "missing": {"argv": [sys.executable, "-c", "pass"], "inputs": ["missing.txt"]},
            "changed": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('input.txt').write_text('after')"],
                        "inputs": ["input.txt"]},
        })
        record = run_workflow(flow, keep_going=True)
        kinds = {item["name"]: item["failure_kind"] for item in diagnose_record(record)["issues"]}
        self.assertEqual(kinds, {"deadline": "task_deadline", "missing": "unavailable_file",
                                 "changed": "snapshot_changed"})
        issues = {item["name"]: item for item in diagnose_record(record)["issues"]}
        self.assertEqual(issues["missing"]["details"]["files"], [{"path": "missing.txt", "code": "input_missing"}])
        self.assertIn("inputs", issues["changed"]["details"]["fields"])
        self.assertEqual(issues["changed"]["details"]["paths"], ["input.txt"])
        self.assertNotIn("input.txt", render_diagnosis(diagnose_record(record), language="en"))

    def test_removed_and_added_inputs_are_reported_without_unsafe_paths(self):
        (self.root / "input.txt").write_text("before", encoding="utf-8")
        flow = self.workflow({"remove": {"argv": [sys.executable, "-c",
            "from pathlib import Path; Path('input.txt').unlink()"], "inputs": ["input.txt"]}})
        record = run_workflow(flow)
        task = record["tasks"][0]
        self.assertEqual(task["failure_kind"], "snapshot_changed")
        self.assertEqual(task["snapshot_paths"], ["input.txt"])
        task["snapshot_paths"] += ["../secret", "/secret", "C:/secret", "bad\npath", "bad\\path"]
        self.assertEqual(diagnose_record(record)["issues"][0]["details"]["paths"], ["input.txt"])
        flow = self.workflow({"add": {"argv": [sys.executable, "-c",
            "from pathlib import Path; Path('new.txt').write_text('new')"], "input_globs": ["*.txt"]}})
        task = run_workflow(flow)["tasks"][0]
        self.assertEqual(task["snapshot_paths"], ["new.txt"])

    def test_changed_dependency_outputs_are_identified_and_filtered(self):
        flow = self.workflow({
            "first": {"argv": [sys.executable, "-c", "from pathlib import Path; "
                "Path('a').write_text('a'); Path('b').write_text('b')"], "outputs": ["a", "b"]},
            "second": {"argv": [sys.executable, "-c", "open('c','w').close()"], "outputs": ["c"]},
            "consume": {"argv": [sys.executable, "-c", "from pathlib import Path; "
                "Path('a').unlink(); Path('c').write_text('changed')"], "depends_on": ["first", "second"]},
        })
        record = run_workflow(flow, ["consume"])
        task = record["tasks"][-1]
        self.assertEqual(task["snapshot_dependencies"], {"first": ["a"], "second": ["c"]})
        task["snapshot_dependencies"]["first"] += ["../secret", "bad\npath"]
        task["snapshot_dependencies"]["bad/name"] = ["secret"]
        details = diagnose_record(record)["issues"][0]["details"]
        self.assertEqual(details, {"fields": ["dependencies"], "dependencies": {"first": ["a"], "second": ["c"]}})
        self.assertNotIn("secret", render_diagnosis(diagnose_record(record), language="en"))

    def test_local_details_are_validated_and_excluded_from_markdown(self):
        record = {"id": "a" * 32, "status": "failed", "tasks": [
            {"name": "env", "status": "failed", "failure_kind": "missing_environment",
             "failure_details": {"variables": ["API_TOKEN", "bad\nname", "a=b"]}},
            {"name": "file", "status": "failed", "failure_kind": "unavailable_file",
             "failure_details": {"files": [{"path": "safe.txt", "code": "input_missing"},
                                          {"path": "../secret", "code": "input_missing"}]}},
            {"name": "cwd", "status": "failed", "failure_kind": "unavailable_working_directory",
             "failure_details": {"directory_status": "missing", "directory": "../secret"}},
        ]}
        result = diagnose_record(record)
        self.assertEqual(result["issues"][0]["details"], {"variables": ["API_TOKEN"]})
        self.assertEqual(result["issues"][1]["details"], {"files": [{"path": "safe.txt", "code": "input_missing"}]})
        self.assertEqual(result["issues"][2]["details"], {"directory_status": "missing"})
        markdown = render_diagnosis(result, language="en")
        self.assertNotIn("API_TOKEN", markdown)
        self.assertNotIn("safe.txt", markdown)

    def test_legacy_and_incomplete_causes_do_not_expose_raw_errors(self):
        record = {"id": "a" * 32, "status": "failed", "tasks": [
            {"name": "failed", "status": "failed", "returncode": 2, "error": "secret"},
            {"name": "loop", "status": "skipped", "blocked_by": ["loop", "failed", "missing"]},
        ]}
        result = diagnose_record(record)
        self.assertFalse(result["plan_recorded"])
        self.assertEqual(result["issues"][0]["failure_kind"], "exit_code")
        self.assertEqual(result["issues"][1]["causes"], ["failed"])
        self.assertTrue(result["issues"][1]["causes_unresolved"])
        self.assertNotIn("secret", json.dumps(result))
        record["tasks"][0]["name"] = "bad\nname"
        with self.assertRaises(WorkflowError):
            diagnose_record(record)

    def test_success_has_no_issues(self):
        flow = self.workflow({"ok": {"argv": [sys.executable, "-c", "pass"]}})
        self.assertEqual(diagnose_record(run_workflow(flow))["issues"], [])


if __name__ == "__main__":
    unittest.main()
