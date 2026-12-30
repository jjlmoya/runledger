import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path

from runledger.bundle import export_bundle
from runledger.github_action import annotate_failures
from runledger.pins import set_pin
from runledger.storage import show_run


class GitHubActionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.workflow = self.root / "flow.json"
        self.output = self.root / "output"
        self.summary = self.root / "summary"
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "print('private-console')"],
                      "env": {"TOKEN": "private-value"}},
        }}), encoding="utf-8")

    def action(self, **overrides):
        env = os.environ.copy()
        env.update({
            "RUNLEDGER_ACTION_WORKFLOW": str(self.workflow), "RUNLEDGER_ACTION_TARGETS": "build",
            "RUNLEDGER_ACTION_JOBS": "1", "RUNLEDGER_ACTION_NO_CACHE": "false",
            "RUNLEDGER_ACTION_RUN_TIMEOUT": "",
            "RUNLEDGER_ACTION_RESTORE": "false", "RUNLEDGER_ACTION_KEEP_GOING": "false",
            "RUNLEDGER_ACTION_SUMMARY": "true", "GITHUB_OUTPUT": str(self.output),
            "RUNLEDGER_ACTION_INCLUDE_GRAPH": "false",
            "RUNLEDGER_ACTION_SHOW_LOGS": "false",
            "RUNLEDGER_ACTION_BUNDLE_PATH": "",
            "RUNLEDGER_ACTION_JUNIT_PATH": "",
            "RUNLEDGER_ACTION_BUNDLE_INCLUDE_ARTIFACTS": "false",
            "RUNLEDGER_ACTION_FORCE": "",
            "RUNLEDGER_ACTION_REVIEW_WORKFLOW": "false",
            "RUNLEDGER_ACTION_TIMING_BASELINE": "", "RUNLEDGER_ACTION_MAX_REGRESSION": "",
            "RUNLEDGER_ACTION_TIMING_BASELINE_PINNED": "false",
            "RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "", "RUNLEDGER_ACTION_TIMING_MIN_SAMPLES": "",
            "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "",
            "RUNLEDGER_ACTION_TIMING_BASELINE_BUNDLE": "", "RUNLEDGER_ACTION_TIMING_BASELINE_SHA256": "",
            "GITHUB_STEP_SUMMARY": str(self.summary), "PYTHONIOENCODING": "utf-8",
        })
        env.update(overrides)
        return subprocess.run([sys.executable, "-m", "runledger.github_action"], env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def test_success_exports_id_and_redacted_summary(self):
        result = self.action()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status=succeeded", self.output.read_text())
        self.assertIn("# Runledger execution report", self.summary.read_text(encoding="utf-8"))
        for secret in ("private-console", "private-value"):
            self.assertNotIn(secret, result.stdout + result.stderr + self.summary.read_text(encoding="utf-8"))

    def test_optional_execution_graph_requires_summary(self):
        result = self.action(RUNLEDGER_ACTION_INCLUDE_GRAPH="true", RUNLEDGER_ACTION_SUMMARY="false")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / ".runledger").exists())
        result = self.action(RUNLEDGER_ACTION_INCLUDE_GRAPH="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = self.summary.read_text(encoding="utf-8")
        self.assertIn("## Execution graph\n\n```mermaid", summary)
        self.assertIn('n0["build<br/>Succeeded"]', summary)
        self.assertNotIn("private-value", summary)

    def test_run_timeout_is_reported_and_invalid_limits_do_not_start(self):
        for value in ("0", "-1", "nan", "inf", "invalid"):
            with self.subTest(value=value):
                result = self.action(RUNLEDGER_ACTION_RUN_TIMEOUT=value)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse((self.root / ".runledger").exists())
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "import time; time.sleep(10)"]}}}))
        result = self.action(RUNLEDGER_ACTION_RUN_TIMEOUT="0.5")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("status=interrupted", self.output.read_text())
        self.assertIn("interruption=run_timeout", self.output.read_text())
        self.assertIn("Runledger execution report", self.summary.read_text(encoding="utf-8"))

    def test_workflow_change_is_reported_as_an_interruption(self):
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; import time; "
                     "Path('flow.json').write_text('{}'); time.sleep(10)"]}}}), encoding="utf-8")
        result = self.action()
        self.assertEqual(result.returncode, 130, result.stderr)
        self.assertIn("interruption=workflow_changed", self.output.read_text())
        self.assertIn("Workflow file changed", self.summary.read_text(encoding="utf-8"))

    def test_changed_outputs_are_reported_as_an_interruption(self):
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('original')"], "outputs": ["out"]},
            "mutate": {"argv": [sys.executable, "-c", "open('out','w').write('changed')"]},
        }}), encoding="utf-8")
        result = self.action(RUNLEDGER_ACTION_TARGETS="build mutate")
        self.assertEqual(result.returncode, 130, result.stderr)
        self.assertIn("interruption=outputs_changed", self.output.read_text())
        self.assertIn("Outputs changed before the run finished", self.summary.read_text(encoding="utf-8"))
        self.assertIn("Run interruption · Outputs changed before the run finished", self.summary.read_text(encoding="utf-8"))

    def test_changed_inputs_are_reported_as_an_interruption(self):
        (self.root / "input").write_text("before", encoding="utf-8")
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "pass"], "inputs": ["input"]},
            "mutate": {"argv": [sys.executable, "-c", "open('input','w').write('after')"], "depends_on": ["build"]},
        }}), encoding="utf-8")
        result = self.action(RUNLEDGER_ACTION_TARGETS="mutate")
        self.assertEqual(result.returncode, 130, result.stderr)
        self.assertIn("interruption=fingerprint_unverified", self.output.read_text())
        self.assertIn("Final task fingerprints could not be verified", self.summary.read_text(encoding="utf-8"))

    def test_failure_is_reported_and_summary_can_be_disabled(self):
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
        }}))
        result = self.action(RUNLEDGER_ACTION_SUMMARY="false")
        self.assertEqual(result.returncode, 1)
        self.assertIn("status=failed", self.output.read_text())
        self.assertFalse(self.summary.exists())
        self.assertIn("::error title=Runledger task build::build failed (exit code 4)", result.stdout)

    def test_failed_summary_includes_redacted_causal_diagnosis(self):
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "print('private-console'); raise SystemExit(4)"],
                      "env": {"TOKEN": "private-value"}},
            "report": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }}), encoding="utf-8")
        result = self.action(RUNLEDGER_ACTION_TARGETS="report", RUNLEDGER_ACTION_KEEP_GOING="true")
        self.assertEqual(result.returncode, 1, result.stderr)
        summary = self.summary.read_text(encoding="utf-8")
        self.assertIn("## Runledger failure diagnosis", summary)
        self.assertIn("| `build` | Failed | Command failed · Exit code 4 |", summary)
        self.assertIn("| `report` | Skipped | Causes build |", summary)
        self.assertIn("### Suggested checks", summary)
        self.assertIn("Inspect the task's stderr locally", summary)
        for secret in ("private-console", "private-value"):
            self.assertNotIn(secret, summary)

    def test_annotations_can_be_disabled_and_do_not_expose_errors(self):
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
        }}))
        result = self.action(RUNLEDGER_ACTION_ANNOTATIONS="false")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("::error", result.stdout)
        output = io.StringIO()
        tasks = [{"name": "bad\n::error::secret", "status": "failed", "error": "private-value"}
                 for _ in range(12)]
        with redirect_stdout(output):
            annotate_failures({"tasks": tasks})
        self.assertEqual(output.getvalue().count("::error title="), 10)
        self.assertIn("unknown failed", output.getvalue())
        self.assertIn("omitted 2", output.getvalue())
        self.assertNotIn("secret", output.getvalue())
        self.assertNotIn("private-value", output.getvalue())
        invalid = self.action(RUNLEDGER_ACTION_ANNOTATIONS="yes")
        self.assertEqual(invalid.returncode, 2)

    def test_optional_bundle_exports_without_console_logs(self):
        bundle = self.root / "evidence.zip"
        result = self.action(RUNLEDGER_ACTION_BUNDLE_PATH=str(bundle))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"bundle-path={bundle}", self.output.read_text())
        self.assertIn(f"bundle-sha256={hashlib.sha256(bundle.read_bytes()).hexdigest()}\n", self.output.read_text())
        with zipfile.ZipFile(bundle) as archive:
            self.assertIn("summary.json", archive.namelist())
            self.assertFalse(any(name.startswith("logs/") for name in archive.namelist()))
        original = bundle.read_bytes()
        invalid = self.action(RUNLEDGER_ACTION_BUNDLE_PATH=str(bundle))
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(bundle.read_bytes(), original)

    def test_bundle_artifacts_are_explicit_and_verifiable(self):
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "open('out.txt','w').write('artifact-data')"],
            "outputs": ["out.txt"], "cache": True,
        }}}), encoding="utf-8")
        bundle = self.root / "with-artifacts.zip"
        result = self.action(RUNLEDGER_ACTION_BUNDLE_PATH=str(bundle), RUNLEDGER_ACTION_BUNDLE_INCLUDE_ARTIFACTS="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertTrue(manifest["includes_artifacts"])
            self.assertEqual(archive.read("artifacts/" + hashlib.sha256(b"artifact-data").hexdigest()), b"artifact-data")
            self.assertFalse(any(name.startswith("logs/") for name in archive.namelist()))

    def test_failed_run_can_export_bundle(self):
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "raise SystemExit(4)"]}}}))
        bundle = self.root / "failed.zip"
        result = self.action(RUNLEDGER_ACTION_BUNDLE_PATH=str(bundle))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(bundle.is_file())
        self.assertIn(f"bundle-path={bundle}", self.output.read_text())
        self.assertIn(f"bundle-sha256={hashlib.sha256(bundle.read_bytes()).hexdigest()}\n", self.output.read_text())

    def test_junit_export_preserves_failure_and_never_overwrites(self):
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "print('private-log'); raise SystemExit(4)"]}}}))
        report = self.root / "results.xml"
        result = self.action(RUNLEDGER_ACTION_JUNIT_PATH=str(report))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"junit-path={report}\n", self.output.read_text())
        contents = report.read_bytes()
        self.assertNotIn(b"private-log", contents)
        self.assertEqual(ET.fromstring(contents).find("testsuite").get("failures"), "1")
        rejected = self.action(RUNLEDGER_ACTION_JUNIT_PATH=str(report))
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(report.read_bytes(), contents)

    def test_invalid_junit_destinations_are_rejected_before_execution(self):
        path = self.root / "same.xml"
        for options in ({"RUNLEDGER_ACTION_JUNIT_PATH": str(self.root / "missing" / "report.xml")},
                        {"RUNLEDGER_ACTION_JUNIT_PATH": str(path) + "\nextra"},
                        {"RUNLEDGER_ACTION_JUNIT_PATH": str(path), "RUNLEDGER_ACTION_BUNDLE_PATH": str(path)}):
            with self.subTest(options=options):
                self.assertEqual(self.action(**options).returncode, 2)
                self.assertFalse((self.root / ".runledger").exists())

    def test_force_reruns_only_named_tasks(self):
        self.workflow.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"], "outputs": ["out"], "cache": True},
            "other": {"argv": [sys.executable, "-c", "open('report','w').write('ok')"], "depends_on": ["build"],
                      "outputs": ["report"], "cache": True},
        }}), encoding="utf-8")
        self.assertEqual(self.action(RUNLEDGER_ACTION_TARGETS="other").returncode, 0)
        self.output.unlink()
        result = self.action(RUNLEDGER_ACTION_TARGETS="other", RUNLEDGER_ACTION_FORCE="build")
        self.assertEqual(result.returncode, 0, result.stderr)
        run_id = dict(line.split("=", 1) for line in self.output.read_text().splitlines())["run-id"]
        record = show_run(run_id, self.root)
        self.assertEqual(record["options"]["force"], ["build"])
        self.assertEqual(record["tasks"][0]["cache"]["reason"], "forced")
        self.assertEqual([task["status"] for task in record["tasks"]], ["succeeded", "cached"])

    def test_invalid_inputs_do_not_execute(self):
        for options in ({"RUNLEDGER_ACTION_JOBS": "0"}, {"RUNLEDGER_ACTION_TARGETS": "build;echo"},
                        {"RUNLEDGER_ACTION_BUNDLE_INCLUDE_ARTIFACTS": "true"},
                        {"RUNLEDGER_ACTION_BUNDLE_INCLUDE_ARTIFACTS": "yes"},
                        {"RUNLEDGER_ACTION_FORCE": "build;echo"},
                        {"RUNLEDGER_ACTION_FORCE": "build", "RUNLEDGER_ACTION_NO_CACHE": "true"},
                        {"RUNLEDGER_ACTION_NO_CACHE": "true", "RUNLEDGER_ACTION_RESTORE": "true"},
                        {"RUNLEDGER_ACTION_SUMMARY": "yes"}):
            with self.subTest(options=options):
                result = self.action(**options)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(self.output.exists())
                self.assertFalse((self.root / ".runledger").exists())

    def test_invalid_workflow_reports_safe_diagnostics_before_execution(self):
        self.workflow.write_text('{"tasks":', encoding="utf-8")
        syntax = self.action()
        self.assertEqual(syntax.returncode, 2)
        self.assertIn("invalid_json", syntax.stderr)
        self.assertIn("line 1, column", syntax.stderr)
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "private-command"],
            "env": {"TOKEN": "private-value"}, "inputs": ["../private-path"],
        }}}), encoding="utf-8")
        invalid = self.action()
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("unsafe_path at /tasks/build/inputs/0", invalid.stderr)
        for secret in ("private-command", "private-value", "private-path"):
            self.assertNotIn(secret, invalid.stdout + invalid.stderr)
        self.workflow.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable]}}}), encoding="utf-8")
        unknown = self.action(RUNLEDGER_ACTION_TARGETS="unknown")
        self.assertIn("unknown_task", unknown.stderr)
        self.assertFalse(self.output.exists())
        self.assertFalse((self.root / ".runledger").exists())

    def test_base_selects_changed_tasks_and_reports_skips(self):
        source = self.root / "source.txt"
        source.write_text("first")
        workflow = json.loads(self.workflow.read_text())
        workflow["tasks"]["build"]["inputs"] = ["source.txt"]
        self.workflow.write_text(json.dumps(workflow))
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)
        git("init")
        git("add", "flow.json", "source.txt")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "baseline")
        skipped = self.action(RUNLEDGER_ACTION_BASE="HEAD", RUNLEDGER_ACTION_REVIEW_WORKFLOW="true")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertIn("status=no_tasks", self.output.read_text())
        self.assertIn("run-id=\n", self.output.read_text())
        self.assertIn("workflow skipped", self.summary.read_text(encoding="utf-8"))
        self.assertIn("Runledger workflow definition comparison", self.summary.read_text(encoding="utf-8"))
        self.assertFalse((self.root / ".runledger").exists())
        source.write_text("second")
        workflow["tasks"]["build"]["env"]["TOKEN"] = "private-after"
        self.workflow.write_text(json.dumps(workflow))
        run = self.action(RUNLEDGER_ACTION_BASE="HEAD", RUNLEDGER_ACTION_REVIEW_WORKFLOW="true")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("status=succeeded", self.output.read_text())
        self.assertIn("| build | changed | env |", self.summary.read_text(encoding="utf-8"))
        self.assertNotIn("private-after", self.summary.read_text(encoding="utf-8"))
        invalid = self.action(RUNLEDGER_ACTION_BASE="--invalid-revision")
        self.assertEqual(invalid.returncode, 2)

    def test_workflow_review_requires_base_and_summary(self):
        for options in ({"RUNLEDGER_ACTION_REVIEW_WORKFLOW": "true"},
                        {"RUNLEDGER_ACTION_REVIEW_WORKFLOW": "true", "RUNLEDGER_ACTION_BASE": "HEAD",
                         "RUNLEDGER_ACTION_SUMMARY": "false"}):
            result = self.action(**options)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((self.root / ".runledger").exists())

    def test_timing_budget_reports_regressions_and_incomparable_runs(self):
        delay = self.root / "delay"
        delay.write_text("0")
        self.workflow.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "import time; from pathlib import Path; time.sleep(float(Path('delay').read_text()))"],
            "inputs": ["delay"],
        }}}))
        first = self.action(RUNLEDGER_ACTION_NO_CACHE="true")
        self.assertEqual(first.returncode, 0, first.stderr)
        baseline = dict(line.split("=", 1) for line in self.output.read_text().splitlines())["run-id"]
        options = {"RUNLEDGER_ACTION_TIMING_BASELINE": baseline, "RUNLEDGER_ACTION_MAX_REGRESSION": "100",
                   "RUNLEDGER_ACTION_NO_CACHE": "true"}
        self.output.unlink()
        within = self.action(**options)
        self.assertEqual(within.returncode, 0, within.stderr)
        self.assertIn("timing-status=within_budget", self.output.read_text())
        self.assertIn("wall-delta-seconds=", self.output.read_text())
        self.assertIn("## Timing budget", self.summary.read_text(encoding="utf-8"))
        delay.write_text("0.7")
        self.output.unlink()
        regressed = self.action(**{**options, "RUNLEDGER_ACTION_MAX_REGRESSION": "0"})
        self.assertEqual(regressed.returncode, 1, regressed.stderr)
        self.assertIn("timing-status=regressed", self.output.read_text())
        self.output.unlink()
        unavailable = self.action(**{**options, "RUNLEDGER_ACTION_JOBS": "2"})
        self.assertEqual(unavailable.returncode, 2, unavailable.stderr)
        self.assertIn("timing-status=unavailable", self.output.read_text())
        self.assertIn("different_execution_conditions", self.summary.read_text(encoding="utf-8"))
        self.output.unlink()
        task_only = {"RUNLEDGER_ACTION_TIMING_BASELINE": baseline, "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "0",
                     "RUNLEDGER_ACTION_NO_CACHE": "true"}
        regressed = self.action(**task_only)
        self.assertEqual(regressed.returncode, 1, regressed.stderr)
        self.assertIn("task-timing-status=regressed", self.output.read_text())
        self.assertIn("max-task-delta-seconds=", self.output.read_text())
        self.assertIn("`build`:", self.summary.read_text(encoding="utf-8"))
        self.output.unlink()
        unavailable = self.action(**{**task_only, "RUNLEDGER_ACTION_JOBS": "2"})
        self.assertEqual(unavailable.returncode, 2, unavailable.stderr)
        self.assertIn("task-timing-status=unavailable", self.output.read_text())

    def test_invalid_timing_budget_never_starts_workflow(self):
        for options in ({"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd"},
                        {"RUNLEDGER_ACTION_MAX_REGRESSION": "1"},
                        {"RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "1"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd", "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "inf"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd", "RUNLEDGER_ACTION_MAX_REGRESSION": "nan"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd", "RUNLEDGER_ACTION_MAX_REGRESSION": "-1"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd", "RUNLEDGER_ACTION_MAX_REGRESSION": "1",
                         "RUNLEDGER_ACTION_BASE": "HEAD"}):
            with self.subTest(options=options):
                self.assertEqual(self.action(**options).returncode, 2)
                self.assertFalse((self.root / ".runledger").exists())
                self.assertFalse(self.output.exists())

    def test_pinned_timing_selects_baseline_and_reports_unavailable(self):
        first = self.action(RUNLEDGER_ACTION_NO_CACHE="true")
        self.assertEqual(first.returncode, 0, first.stderr)
        baseline = dict(line.split("=", 1) for line in self.output.read_text().splitlines())["run-id"]
        set_pin(baseline, self.root, note="Release baseline")
        options = {"RUNLEDGER_ACTION_TIMING_BASELINE_PINNED": "true", "RUNLEDGER_ACTION_NO_CACHE": "true",
                   "RUNLEDGER_ACTION_MAX_REGRESSION": "30", "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "30"}
        self.output.unlink()
        selected = self.action(**options)
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn(f"timing-baseline-id={baseline}", self.output.read_text())
        self.assertIn("task-timing-status=within_budget", self.output.read_text())
        self.assertIn(f"Pinned timing baseline: `{baseline}`", self.summary.read_text(encoding="utf-8"))
        self.output.unlink()
        unavailable = self.action(**{**options, "RUNLEDGER_ACTION_JOBS": "2"})
        self.assertEqual(unavailable.returncode, 2, unavailable.stderr)
        self.assertIn("timing-status=unavailable", self.output.read_text())
        self.assertIn("no_comparable_pinned_run", self.summary.read_text(encoding="utf-8"))
        self.assertNotIn("timing-baseline-id=", self.output.read_text())

    def test_pinned_timing_conflicts_are_rejected_before_execution(self):
        for extra in ({}, {"RUNLEDGER_ACTION_TIMING_BASELINE": "abcd"},
                      {"RUNLEDGER_ACTION_TIMING_BASELINE_BUNDLE": "archive.zip"},
                      {"RUNLEDGER_ACTION_BASE": "HEAD"}):
            options = {"RUNLEDGER_ACTION_TIMING_BASELINE_PINNED": "true", **extra}
            if extra:
                options["RUNLEDGER_ACTION_MAX_REGRESSION"] = "1"
            result = self.action(**options)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse((self.root / ".runledger").exists())
        self.assertEqual(self.action(RUNLEDGER_ACTION_TIMING_BASELINE_PINNED="yes").returncode, 2)

    def test_historical_timing_reports_samples_and_insufficient_history(self):
        options = {"RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "3", "RUNLEDGER_ACTION_TIMING_MIN_SAMPLES": "2",
                   "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "30", "RUNLEDGER_ACTION_NO_CACHE": "true"}
        first = self.action(**options)
        self.assertEqual(first.returncode, 2, first.stderr)
        self.assertIn("insufficient_comparable_history", self.summary.read_text(encoding="utf-8"))
        second = self.action(RUNLEDGER_ACTION_NO_CACHE="true")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.output.unlink()
        third = self.action(**options)
        self.assertEqual(third.returncode, 0, third.stderr)
        outputs = dict(line.split("=", 1) for line in self.output.read_text().splitlines())
        self.assertEqual(outputs["task-timing-status"], "within_budget")
        self.assertEqual(len(outputs["timing-baseline-samples"].split(",")), 2)
        self.assertNotIn(outputs["run-id"], outputs["timing-baseline-samples"])
        self.assertIn("Historical timing baseline: `selected`", self.summary.read_text(encoding="utf-8"))

    def test_invalid_historical_timing_options_do_not_start_workflow(self):
        for options in ({"RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "0"},
                        {"RUNLEDGER_ACTION_TIMING_MIN_SAMPLES": "1"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "2", "RUNLEDGER_ACTION_TIMING_MIN_SAMPLES": "3"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "2", "RUNLEDGER_ACTION_TIMING_BASELINE_PINNED": "true"},
                        {"RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY": "2", "RUNLEDGER_ACTION_TIMING_BASELINE": "abcd"}):
            with self.subTest(options=options):
                result = self.action(**{**options, "RUNLEDGER_ACTION_MAX_REGRESSION": "1"})
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse((self.root / ".runledger").exists())

    def test_portable_timing_baseline_works_in_a_different_workspace(self):
        first = self.action(RUNLEDGER_ACTION_NO_CACHE="true")
        self.assertEqual(first.returncode, 0, first.stderr)
        identifier = dict(line.split("=", 1) for line in self.output.read_text().splitlines())["run-id"]
        archive = self.root / "baseline.zip"
        exported = export_bundle(identifier, archive, self.root)
        other = self.root / "other"
        other.mkdir()
        copied = other / self.workflow.name
        copied.write_bytes(self.workflow.read_bytes())
        self.workflow = copied
        self.output.unlink()
        options = {"RUNLEDGER_ACTION_TIMING_BASELINE_BUNDLE": str(archive),
                   "RUNLEDGER_ACTION_TIMING_BASELINE_SHA256": exported["sha256"],
                   "RUNLEDGER_ACTION_MAX_REGRESSION": "100", "RUNLEDGER_ACTION_MAX_TASK_REGRESSION": "100",
                   "RUNLEDGER_ACTION_NO_CACHE": "true"}
        bad = self.action(**{**options, "RUNLEDGER_ACTION_TIMING_BASELINE_SHA256": "0" * 64})
        self.assertEqual(bad.returncode, 2)
        self.assertFalse((other / ".runledger").exists())
        result = self.action(**options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("timing-status=within_budget", self.output.read_text())
        self.assertIn("task-timing-status=within_budget", self.output.read_text())
        self.output.unlink()
        conflict = self.action(**{**options, "RUNLEDGER_ACTION_TIMING_BASELINE": identifier})
        self.assertEqual(conflict.returncode, 2)
        self.assertFalse(self.output.exists())

    def test_failed_logs_are_opt_in_bounded_and_disable_workflow_commands(self):
        script = ("import sys; print('x' * 20000, flush=True); "
                  "sys.stdout.buffer.write(('::error::private-log ' + chr(0x1f600) + chr(10)).encode('utf-8')); "
                  "raise SystemExit(2)")
        self.workflow.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", script]}}}))
        hidden = self.action()
        self.assertNotIn("private-log", hidden.stdout)
        shown = self.action(RUNLEDGER_ACTION_SHOW_LOGS="true")
        self.assertEqual(shown.returncode, 1)
        self.assertIn("private-log 😀", shown.stdout)
        self.assertIn("stdout (tail)", shown.stdout)
        self.assertLess(len(shown.stdout), 18000)
        stop = shown.stdout.split("::stop-commands::", 1)[1].splitlines()[0]
        self.assertIn(f"::{stop}::", shown.stdout)
        self.assertLess(shown.stdout.index("::stop-commands::"), shown.stdout.index("::error::private-log"))
        self.assertLess(shown.stdout.index("::error::private-log"), shown.stdout.index(f"::{stop}::"))


if __name__ == "__main__":
    unittest.main()
