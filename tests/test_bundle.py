import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from runledger.bundle import bundle_graph, bundle_timing, bundle_trace, diagnose_bundle, export_bundle, inspect_bundle, report_bundle, unpack_bundle, verify_bundle
from runledger.graph import render_run_mermaid
from runledger.timeline import run_timeline, timeline_trace
from runledger.timing import analyze_timing
from runledger.compare import compare_bundle_timing, compare_bundles
from runledger.engine import run_workflow
from runledger.diagnose import diagnose_record, render_diagnosis
from runledger.model import WorkflowError, load_workflow


class BundleTests(unittest.TestCase):
    def test_graph_uses_verified_portable_dependencies_without_local_history(self):
        archive = self.root / "graph.zip"
        digest = export_bundle(self.record["id"], archive, self.root, include_logs=True)["sha256"]
        expected = render_run_mermaid(self.record, language="en")
        (self.root / ".runledger").rename(self.root / "hidden-history")
        result = bundle_graph(archive, expected_sha256=digest, language="en")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["graph"], expected)
        for secret in ("secret-console", "secret-argument", "secret-environment", str(self.root)):
            self.assertNotIn(secret, result["graph"])
        command = [sys.executable, "-m", "runledger", "bundle", "graph", str(archive), "--language", "en"]
        cli = subprocess.run([*command, "--sha256", digest], capture_output=True, check=True)
        self.assertEqual(cli.stdout.decode(), expected)
        cli = subprocess.run([*command, "--sha256", digest, "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), result)
        invalid = subprocess.run([*command, "--sha256", "0" * 64, "--json"], capture_output=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["status"], "unavailable")
        self.assertFalse((self.root / ".runledger").exists())

    def test_missing_executable_is_local_and_portable_without_paths(self):
        manifest = self.root / "missing.json"
        executable = self.root / "private-directory" / "missing-tool.exe"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": [str(executable)]}}}))
        record = run_workflow(load_workflow(manifest))
        local = diagnose_record(record)
        issue = local["issues"][0]
        self.assertEqual(issue["failure_kind"], "unavailable_executable")
        self.assertEqual(issue["details"], {"executable": "missing-tool.exe"})
        self.assertIn("Executable unavailable", render_diagnosis(local, language="en"))
        archive = self.root / "missing.zip"
        digest = export_bundle(record["id"], archive, self.root, language="en")["sha256"]
        with zipfile.ZipFile(archive) as source:
            summary = source.read("summary.json")
        self.assertNotIn(b"private-directory", summary)
        self.assertNotIn(b"missing-tool.exe", summary)
        portable = diagnose_bundle(archive, expected_sha256=digest)["issues"][0]
        self.assertEqual(portable["failure_kind"], "unavailable_executable")
        self.assertNotIn("details", portable)

    def test_portable_outcomes_accept_real_retry_and_timeout_sequences(self):
        manifest = self.root / "retries.json"
        manifest.write_text(json.dumps({"tasks": {
            "flaky": {"argv": [sys.executable, "-c", "from pathlib import Path; p=Path('seen'); "
                               "old=p.exists(); p.touch(); raise SystemExit(0 if old else 1)"], "retries": 1},
            "timed": {"argv": [sys.executable, "-c", "import time; time.sleep(10)"],
                      "timeout": 0.3, "retries": 1},
            "after": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["timed"]},
        }}))
        record = run_workflow(load_workflow(manifest), keep_going=True)
        archive = self.root / "retries.zip"
        export_bundle(record["id"], archive, self.root)
        outcomes = inspect_bundle(archive)["summary"]["task_outcomes"]
        self.assertEqual([a["status"] for a in outcomes["flaky"]["attempts"]], ["failed", "succeeded"])
        self.assertEqual([a["status"] for a in outcomes["timed"]["attempts"]], ["timeout", "timeout"])
        self.assertEqual(outcomes["after"]["blocked_by"], ["timed"])

    def test_portable_diagnosis_preserves_failures_without_private_details(self):
        manifest = self.root / "failed.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "raise SystemExit(7)", "secret-argument"],
                      "env": {"TOKEN": "secret-environment"}, "retries": 1},
            "publish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }}))
        record = run_workflow(load_workflow(manifest), keep_going=True)
        archive = self.root / "failed.zip"
        digest = export_bundle(record["id"], archive, self.root)["sha256"]
        with zipfile.ZipFile(archive) as source:
            raw = source.read("summary.json")
            summary = json.loads(raw)
        self.assertNotIn(b"secret-", raw)
        self.assertEqual(len(summary["task_outcomes"]["build"]["attempts"]), 2)
        self.assertEqual(summary["task_outcomes"]["publish"]["blocked_by"], ["build"])
        (self.root / ".runledger").rename(self.root / "hidden-history")
        result = diagnose_bundle(archive, expected_sha256=digest)
        self.assertEqual(result, diagnose_record(record))
        html = report_bundle(archive, expected_sha256=digest, html=True, language="en")["report"]
        self.assertIn("<h2>Failure diagnosis</h2>", html)
        self.assertIn("Command failed · Exit code 7", html)
        self.assertIn("Causes build", html)
        self.assertIn("Inspect the task&#x27;s stderr locally", html)
        for secret in ("secret-argument", "secret-environment", str(self.root)):
            self.assertNotIn(secret, html)
        command = [sys.executable, "-m", "runledger", "bundle", "diagnose", str(archive)]
        cli = subprocess.run([*command, "--sha256", digest, "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), result)
        markdown = subprocess.run([*command, "--markdown", "--language", "en"], capture_output=True, check=True)
        self.assertEqual(markdown.stdout.decode(), render_diagnosis(result, language="en"))
        invalid = subprocess.run([*command, "--sha256", "0" * 64, "--json"], capture_output=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["status"], "invalid")
        for field, value in (("failure_kind", "secret-error"), ("attempts", [{"number": 1, "status": "failed",
                                                                             "returncode": 7, "error": "secret"}])):
            modified = json.loads(raw)
            modified["task_outcomes"]["build"][field] = value
            damaged = self.root / "damaged.zip"
            self.rewrite(archive, damaged, {"summary.json": json.dumps(modified).encode()}, update_manifest=True)
            with self.assertRaises(WorkflowError):
                diagnose_bundle(damaged)
        modified = json.loads(raw)
        modified["task_outcomes"]["publish"]["blocked_by"] = ["publish"]
        damaged = self.root / "bad-link.zip"
        self.rewrite(archive, damaged, {"summary.json": json.dumps(modified).encode()}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            verify_bundle(damaged)
        for attempts in (
            [{"number": 1, "status": "failed", "returncode": 0}],
            [{"number": 1, "status": "succeeded", "returncode": 0},
             {"number": 2, "status": "failed", "returncode": 7}],
            [{"number": 1, "status": "failed", "returncode": 9}],
        ):
            modified = json.loads(raw)
            modified["task_outcomes"]["build"]["attempts"] = attempts
            damaged = self.root / "bad-attempts.zip"
            self.rewrite(archive, damaged, {"summary.json": json.dumps(modified).encode()}, update_manifest=True)
            with self.assertRaises(WorkflowError):
                verify_bundle(damaged)

    def test_interruption_reason_survives_portable_reports_and_is_validated(self):
        manifest = self.root / "slow.json"
        manifest.write_text(json.dumps({"tasks": {"slow": {"argv": [sys.executable, "-c", "import time; time.sleep(10)"]}}}))
        record = run_workflow(load_workflow(manifest), run_timeout=0.3)
        archive = self.root / "interrupted.zip"
        digest = export_bundle(record["id"], archive, self.root, language="en")["sha256"]
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        self.assertEqual(summary["schema_version"], 6)
        self.assertEqual(summary["interruption"], "run_timeout")
        (self.root / ".runledger").rename(self.root / "hidden-history")
        self.assertIn("Run time limit reached", report_bundle(archive, expected_sha256=digest)["report"])
        self.assertIn("Run time limit reached", report_bundle(archive, html=True, language="en")["report"])
        for reason in ("unknown", {"private": "value"}):
            summary["interruption"] = reason
            invalid = self.root / "invalid.zip"
            self.rewrite(archive, invalid, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
            with self.assertRaises(WorkflowError):
                verify_bundle(invalid)

    def test_run_timeout_is_preserved_in_portable_timing_conditions(self):
        manifest = self.root / "workflow.json"
        workflow = load_workflow(manifest)
        record = run_workflow(workflow, run_timeout=60)
        archive = self.root / "timeout.zip"
        export_bundle(record["id"], archive, self.root)
        timing = bundle_timing(archive)["timing"]
        self.assertEqual(timing, analyze_timing(record))
        self.assertEqual(timing["execution_conditions"]["run_timeout"], 60)
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        self.assertEqual(summary["schema_version"], 6)
        summary["schema_version"] = 3
        del summary["task_outcomes"]
        invalid = self.root / "invalid.zip"
        self.rewrite(archive, invalid, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            verify_bundle(invalid)

    def test_trace_uses_verified_events_without_local_history(self):
        archive = self.root / "run.zip"
        expected = timeline_trace(run_timeline(self.record["id"], self.root))
        exported = export_bundle(self.record["id"], archive, self.root)
        (self.root / ".runledger").rename(self.root / "hidden-history")
        self.assertEqual(bundle_trace(archive, expected_sha256=exported["sha256"]), expected)
        command = [sys.executable, "-m", "runledger", "bundle", "trace", str(archive)]
        cli = subprocess.run([*command, "--sha256", exported["sha256"]], capture_output=True, check=True)
        self.assertEqual(json.loads(cli.stdout), expected)
        self.assertNotIn(b"secret-", cli.stdout)
        invalid = subprocess.run([*command, "--sha256", "0" * 64], capture_output=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(invalid.stdout, b"")
        without_events = self.root / "without-events.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(without_events, "w") as target:
            members = {name: source.read(name) for name in source.namelist() if name != "events.jsonl"}
            manifest = json.loads(members["manifest.json"])
            manifest["includes_events"] = False
            del manifest["files"]["events.jsonl"]
            members["manifest.json"] = json.dumps(manifest).encode()
            for name, data in members.items():
                target.writestr(name, data)
        self.assertEqual(verify_bundle(without_events)["status"], "verified")
        with self.assertRaisesRegex(WorkflowError, "línea temporal fiable"):
            bundle_trace(without_events)

    def test_html_report_is_rendered_from_verified_bundle_without_local_history(self):
        archive = self.root / "run.zip"
        exported = export_bundle(self.record["id"], archive, self.root, include_logs=True)
        (self.root / ".runledger").rename(self.root / "hidden-history")
        result = report_bundle(archive, expected_sha256=exported["sha256"], html=True, language="en")
        report = result["report"]
        self.assertIn("Runledger execution report", report)
        self.assertIn("<svg", report)
        self.assertIn('class="dependency-graph" role="img" aria-label="Execution graph"', report)
        self.assertIn("<title>build · Succeeded</title>", report)
        self.assertIn(self.record["tasks"][0]["fingerprint"], report)
        for secret in ("secret-console", "secret-argument", "secret-environment", str(self.root)):
            self.assertNotIn(secret, report)
        command = [sys.executable, "-m", "runledger", "bundle", "report", str(archive), "--html", "--language", "en"]
        cli = subprocess.run([*command, "--sha256", exported["sha256"]], capture_output=True, check=True)
        self.assertEqual(cli.stdout.decode("utf-8"), report)
        invalid = subprocess.run([*command, "--sha256", "0" * 64, "--json"], capture_output=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["status"], "invalid")

    def test_portable_timing_budget_checks_digests_and_comparability(self):
        manifest = self.root / "workflow.json"
        delay = self.root / "delay"
        delay.write_text("0")
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "import time; from pathlib import Path; time.sleep(float(Path('delay').read_text()))"],
            "inputs": ["delay"],
        }}}))
        first = run_workflow(load_workflow(manifest), use_cache=False)
        baseline = self.root / "baseline.zip"
        digest = export_bundle(first["id"], baseline, self.root)["sha256"]
        delay.write_text("0.7")
        second = run_workflow(load_workflow(manifest), use_cache=False)
        current = self.root / "current.zip"
        current_digest = export_bundle(second["id"], current, self.root)["sha256"]
        result = compare_bundle_timing(current, baseline, sha256=current_digest, baseline_sha256=digest,
                                       max_regression_seconds=0)
        self.assertEqual(result["budget"]["status"], "regressed")
        self.assertTrue(result["timing_comparability"]["comparable"])
        task_result = compare_bundle_timing(current, baseline, max_task_regression_seconds=0)
        self.assertEqual(task_result["task_budget"]["status"], "regressed")
        self.assertEqual(task_result["task_budget"]["tasks"][0]["name"], "build")
        command = [sys.executable, "-m", "runledger", "bundle", "timing", str(current), "--baseline", str(baseline), "--json"]
        task_cli = subprocess.run([*command, "--max-task-regression", "0", "--max-regression", "100"], capture_output=True)
        self.assertEqual(task_cli.returncode, 1, task_cli.stderr)
        self.assertEqual(json.loads(task_cli.stdout)["task_budget"]["status"], "regressed")
        for limit, status, code in ((0, "regressed", 1), (100, "within_budget", 0)):
            cli = subprocess.run([*command, "--max-regression", str(limit), "--sha256", current_digest,
                                  "--baseline-sha256", digest], capture_output=True)
            self.assertEqual(cli.returncode, code, cli.stderr)
            self.assertEqual(json.loads(cli.stdout)["budget"]["status"], status)
        bad = subprocess.run([*command, "--baseline-sha256", "0" * 64], capture_output=True)
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(json.loads(bad.stdout)["status"], "invalid")
        renamed = self.root / "other.json"
        renamed.write_bytes(manifest.read_bytes())
        other = run_workflow(load_workflow(renamed), use_cache=False)
        other_bundle = self.root / "other.zip"
        export_bundle(other["id"], other_bundle, self.root)
        result = compare_bundle_timing(other_bundle, baseline, max_regression_seconds=100)
        self.assertEqual(result["budget"]["status"], "unavailable")
        self.assertEqual(result["budget"]["reason"], "different_workflows")
        self.assertEqual(compare_bundle_timing(other_bundle, baseline, max_task_regression_seconds=100)
                         ["task_budget"]["reason"], "different_workflows")
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "timing", str(other_bundle),
                              "--baseline", str(baseline), "--max-regression", "100", "--json"], capture_output=True)
        self.assertEqual(cli.returncode, 2)
        invalid = subprocess.run([*command, "--max-regression", "nan"], capture_output=True)
        self.assertEqual(invalid.returncode, 2)

    def test_portable_timing_matches_local_and_rejects_invalid_context(self):
        archive = self.root / "run.zip"
        exported = export_bundle(self.record["id"], archive, self.root)
        result = bundle_timing(archive, expected_sha256=exported["sha256"])
        self.assertEqual(result["workflow_file"], "workflow.json")
        self.assertEqual(result["timing"], analyze_timing(self.record))
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "timing", str(archive),
                              "--sha256", exported["sha256"], "--json"], capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout), result)
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        changed = self.root / "changed.zip"
        summary["timing_context"]["dependencies"] = {"build": ["missing"]}
        self.rewrite(archive, changed, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            bundle_timing(changed)

    def test_legacy_bundle_verifies_without_portable_timing_context(self):
        archive = self.root / "run.zip"
        export_bundle(self.record["id"], archive, self.root)
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        summary["schema_version"] = 1
        del summary["timing_context"]
        del summary["task_outcomes"]
        legacy = self.root / "legacy.zip"
        self.rewrite(archive, legacy, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
        self.assertEqual(verify_bundle(legacy)["status"], "verified")
        self.assertEqual(diagnose_bundle(legacy)["issues"], [])
        with self.assertRaisesRegex(WorkflowError, "contexto suficiente"):
            bundle_timing(legacy)
        with self.assertRaisesRegex(WorkflowError, "grafo de dependencias"):
            bundle_graph(legacy)
        comparison = compare_bundles(archive, legacy)
        self.assertIsNone(comparison["timing"])
        self.assertEqual(comparison["timing_comparability"]["reason"], "missing_timing_context")

    def test_version_two_timing_context_remains_readable(self):
        archive = self.root / "run.zip"
        export_bundle(self.record["id"], archive, self.root)
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        summary["schema_version"] = 2
        del summary["timing_context"]["wall_time_known"]
        del summary["task_outcomes"]
        previous = self.root / "previous.zip"
        self.rewrite(archive, previous, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
        self.assertEqual(bundle_timing(previous)["timing"], analyze_timing(self.record))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "import os; print('secret-console'); open('out','w').write('ok')", "secret-argument"],
            "env": {"SECRET_TOKEN": "secret-environment"}, "outputs": ["out"], "cache": True,
        }}}), encoding="utf-8")
        self.record = run_workflow(load_workflow(manifest))

    def rewrite(self, source, target, changes=None, extra=(), update_manifest=False):
        with zipfile.ZipFile(source) as archive:
            data = {entry.filename: archive.read(entry) for entry in archive.infolist()}
        data.update(changes or {})
        if update_manifest:
            manifest = json.loads(data["manifest.json"])
            manifest["files"] = {name: {"sha256": hashlib.sha256(value).hexdigest(), "size": len(value)}
                                 for name, value in data.items() if name != "manifest.json"}
            data["manifest.json"] = json.dumps(manifest).encode()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(target, "w") as archive:
                for name, value in data.items():
                    archive.writestr(name, value)
                for name, value in extra:
                    archive.writestr(name, value)

    def test_export_is_deterministic_private_and_verifiable_offline(self):
        first, second, verbose = (self.root / name for name in ("one.zip", "two.zip", "logs.zip"))
        export_bundle(self.record["id"], first, self.root)
        export_bundle(self.record["id"], second, self.root)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with zipfile.ZipFile(first) as archive:
            self.assertEqual(set(archive.namelist()), {"manifest.json", "summary.json", "report.md", "events.jsonl"})
            content = b"".join(archive.read(name) for name in archive.namelist())
            for secret in (b"secret-console", b"secret-argument", b"secret-environment"):
                self.assertNotIn(secret, content)
        export_bundle(self.record["id"], verbose, self.root, include_logs=True)
        with zipfile.ZipFile(verbose) as archive:
            self.assertIn(b"secret-console", archive.read("logs/build.stdout"))
        (self.root / ".runledger").rename(self.root / "hidden")
        self.assertEqual(verify_bundle(first)["status"], "verified")
        self.assertTrue(verify_bundle(verbose)["includes_logs"])
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "verify", str(first), "--json"],
                             capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout)["run_id"], self.record["id"])

    def test_inspect_validates_before_returning_summary(self):
        archive = self.root / "inspect.zip"
        export_bundle(self.record["id"], archive, self.root, include_logs=True)
        (self.root / ".runledger").rename(self.root / "hidden")
        result = inspect_bundle(archive)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["summary"]["id"], self.record["id"])
        self.assertEqual(result["summary"]["tasks"][0]["name"], "build")
        self.assertNotIn("secret-console", json.dumps(result))
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "inspect", str(archive), "--json"],
                             capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout), result)
        human = subprocess.run([sys.executable, "-m", "runledger", "bundle", "inspect", str(archive)],
                               capture_output=True, check=True, timeout=10)
        self.assertIn(b"build: succeeded", human.stdout)
        changed = self.root / "changed.zip"
        self.rewrite(archive, changed, {"summary.json": b"{}"})
        with self.assertRaises(WorkflowError):
            inspect_bundle(changed)
        invalid = subprocess.run([sys.executable, "-m", "runledger", "bundle", "inspect", str(changed), "--json"],
                                 capture_output=True, timeout=10)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["status"], "invalid")
        self.assertEqual(invalid.stderr, b"")

    def test_optional_artifacts_are_verified_and_deduplicated(self):
        digest = self.record["tasks"][0]["outputs"]["out"]
        (self.root / "out").write_text("new content", encoding="utf-8")
        archive = self.root / "artifacts.zip"
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "export", self.record["id"], str(archive),
                              "--root", str(self.root), "--include-artifacts", "--json"],
                             check=True, capture_output=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout)["status"], "exported")
        with zipfile.ZipFile(archive) as source:
            self.assertEqual(source.read("artifacts/" + digest), b"ok")
            self.assertNotIn(b"secret-console", b"".join(source.read(n) for n in source.namelist()))
        self.assertTrue(verify_bundle(archive)["includes_artifacts"])
        changed = self.root / "tampered.zip"
        self.rewrite(archive, changed, {"artifacts/" + digest: b"tampered"}, update_manifest=True)
        with self.assertRaisesRegex(WorkflowError, "huella del artefacto"):
            verify_bundle(changed)
        self.rewrite(archive, changed, {"artifacts/" + "f" * 64: b"extra"}, update_manifest=True)
        with self.assertRaisesRegex(WorkflowError, "no coinciden"):
            verify_bundle(changed)

    def test_artifacts_can_use_current_outputs_but_never_changed_content(self):
        manifest = self.root / "uncached.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "open('uncached', 'w').write('current')"], "outputs": ["uncached"],
        }}}), encoding="utf-8")
        record = run_workflow(load_workflow(manifest))
        archive = self.root / "current.zip"
        export_bundle(record["id"], archive, self.root, include_artifacts=True)
        self.assertTrue(verify_bundle(archive)["includes_artifacts"])
        (self.root / "uncached").write_text("changed", encoding="utf-8")
        missing = self.root / "missing.zip"
        with self.assertRaisesRegex(WorkflowError, "ausente, cambiado"):
            export_bundle(record["id"], missing, self.root, include_artifacts=True)
        self.assertFalse(missing.exists())
        with patch("runledger.bundle._MAX_MEMBER", 4), self.assertRaises(WorkflowError):
            export_bundle(self.record["id"], missing, self.root, include_artifacts=True)

    def test_equal_output_contents_share_one_archive_member(self):
        manifest = self.root / "duplicate.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('one').write_text('same'); Path('two').write_text('same')"],
            "outputs": ["one", "two"], "cache": True,
        }}}), encoding="utf-8")
        record = run_workflow(load_workflow(manifest))
        archive = self.root / "duplicate.zip"
        export_bundle(record["id"], archive, self.root, include_artifacts=True)
        with zipfile.ZipFile(archive) as source:
            self.assertEqual(len([name for name in source.namelist() if name.startswith("artifacts/")]), 1)
        self.assertTrue(verify_bundle(archive)["includes_artifacts"])

    def test_unpack_verifies_and_never_overwrites(self):
        archive = self.root / "outputs.zip"
        exported = export_bundle(self.record["id"], archive, self.root, include_artifacts=True)
        destination = self.root / "unpacked"
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "unpack", str(archive), str(destination),
                              "--sha256", exported["sha256"], "--json"], check=True, capture_output=True, timeout=10)
        self.assertEqual(json.loads(cli.stdout)["files"], ["out"])
        self.assertEqual((destination / "out").read_bytes(), b"ok")
        if os.name != "nt":
            self.assertEqual((destination / "out").stat().st_mode & 0o777, 0o600)
        (destination / "out").write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            unpack_bundle(archive, destination)
        self.assertEqual((destination / "out").read_bytes(), b"keep")
        with self.assertRaises(WorkflowError):
            unpack_bundle(archive, self.root / "wrong-hash", expected_sha256="0" * 64)
        self.assertFalse((self.root / "wrong-hash").exists())
        plain = self.root / "plain.zip"
        export_bundle(self.record["id"], plain, self.root)
        with self.assertRaisesRegex(WorkflowError, "no incluye"):
            unpack_bundle(plain, self.root / "plain")

    def test_unpack_rejects_nonportable_and_conflicting_paths_before_writing(self):
        archive, changed = self.root / "outputs.zip", self.root / "changed.zip"
        export_bundle(self.record["id"], archive, self.root, include_artifacts=True)
        with zipfile.ZipFile(archive) as source:
            summary = json.loads(source.read("summary.json"))
        digest = summary["tasks"][0]["outputs"]["out"]
        for paths in (("CON.txt",), ("a", "A/child"), ("folder/x", "FOLDER/y"), ("bad:name",)):
            with self.subTest(paths=paths):
                summary["tasks"][0]["outputs"] = {path: digest for path in paths}
                summary["tasks"][0]["output_modes"] = {path: 0o644 for path in paths}
                self.rewrite(archive, changed, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
                destination = self.root / "unsafe"
                with self.assertRaises(WorkflowError):
                    unpack_bundle(changed, destination)
                self.assertFalse(destination.exists())

    def test_unpack_cleans_up_its_files_on_write_failure(self):
        archive = self.root / "outputs.zip"
        export_bundle(self.record["id"], archive, self.root, include_artifacts=True)
        destination = self.root / "partial"
        with patch("runledger.bundle.Path.chmod", side_effect=OSError("failed")), self.assertRaises(OSError):
            unpack_bundle(archive, destination)
        self.assertFalse(destination.exists())

    def test_unpack_nested_outputs_and_optional_permissions(self):
        manifest = self.root / "nested.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; p=Path('build'); p.mkdir(); "
                     "f=p/'script'; f.write_text('hello'); f.chmod(0o755)"],
            "outputs": ["build/script"], "cache": True,
        }}}), encoding="utf-8")
        record = run_workflow(load_workflow(manifest))
        archive = self.root / "nested.zip"
        export_bundle(record["id"], archive, self.root, include_artifacts=True)
        destination = self.root / "nested"
        unpack_bundle(archive, destination, preserve_modes=True)
        self.assertEqual((destination / "build/script").read_text(encoding="utf-8"), "hello")
        if os.name != "nt":
            self.assertEqual((destination / "build/script").stat().st_mode & 0o777, 0o755)

    def test_refuses_overwrite_and_detects_tampering(self):
        original, changed = self.root / "original.zip", self.root / "changed.zip"
        export_bundle(self.record["id"], original, self.root)
        before = original.read_bytes()
        with self.assertRaises(FileExistsError):
            export_bundle(self.record["id"], original, self.root)
        self.assertEqual(original.read_bytes(), before)
        self.rewrite(original, changed, {"report.md": b"changed"})
        with self.assertRaisesRegex(WorkflowError, "huella"):
            verify_bundle(changed)
        self.rewrite(original, changed, {"events.jsonl": b"{}\n"}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            verify_bundle(changed)
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "verify", str(changed), "--json"],
                             capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["status"], "invalid")
        self.assertEqual(cli.stderr, b"")
        human = subprocess.run([sys.executable, "-m", "runledger", "bundle", "verify", str(changed)],
                               capture_output=True, timeout=10)
        self.assertEqual(human.returncode, 1)
        self.assertEqual(human.stdout, b"")
        self.assertTrue(human.stderr.startswith(b"Paquete no v"))
        self.assertNotIn(b"Traceback", human.stderr)

    def test_verifies_trusted_archive_digest_even_if_member_hashes_are_recomputed(self):
        original, changed = self.root / "original.zip", self.root / "changed.zip"
        exported = export_bundle(self.record["id"], original, self.root)
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        self.assertEqual(exported["sha256"], digest)
        self.assertEqual(verify_bundle(original, expected_sha256=digest.upper())["status"], "verified")
        self.rewrite(original, changed, {"report.md": b"edited report\n"}, update_manifest=True)
        self.assertEqual(verify_bundle(changed)["status"], "verified")
        for expected in (digest, "invalid", "0" * 63):
            with self.subTest(expected=expected), self.assertRaises(WorkflowError):
                verify_bundle(changed, expected_sha256=expected)
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "verify", str(changed),
                              "--sha256", digest, "--json"], capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(json.loads(cli.stdout)["status"], "invalid")
        self.assertEqual(cli.stderr, b"")

    def test_report_reads_verified_markdown_without_extracting(self):
        archive, changed = self.root / "report.zip", self.root / "changed.zip"
        exported = export_bundle(self.record["id"], archive, self.root, language="en")
        with zipfile.ZipFile(archive) as source:
            expected = source.read("report.md")
        (self.root / ".runledger").rename(self.root / "hidden")
        result = report_bundle(archive, expected_sha256=exported["sha256"])
        self.assertEqual(result["report"].encode(), expected)
        cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "report", str(archive),
                              "--sha256", exported["sha256"]], capture_output=True, timeout=10)
        self.assertEqual((cli.returncode, cli.stdout, cli.stderr), (0, expected, b""))
        cli_json = subprocess.run([sys.executable, "-m", "runledger", "bundle", "report", str(archive), "--json"],
                                  capture_output=True, timeout=10, check=True)
        self.assertEqual(json.loads(cli_json.stdout), result)
        self.rewrite(archive, changed, {"report.md": b"edited report\n"}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            report_bundle(changed, expected_sha256=exported["sha256"])
        bad = subprocess.run([sys.executable, "-m", "runledger", "bundle", "report", str(changed),
                              "--sha256", exported["sha256"], "--json"], capture_output=True, timeout=10)
        self.assertEqual((bad.returncode, bad.stderr), (1, b""))
        self.assertEqual(json.loads(bad.stdout)["status"], "invalid")
        self.rewrite(archive, changed, {"report.md": b"\xff"}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            report_bundle(changed)

    def test_inspection_and_comparison_check_trusted_archive_digests(self):
        original, changed = self.root / "original.zip", self.root / "changed.zip"
        exported = export_bundle(self.record["id"], original, self.root)
        digest = exported["sha256"]
        self.rewrite(original, changed, {"report.md": b"edited report\n"}, update_manifest=True)
        self.assertEqual(inspect_bundle(original, expected_sha256=digest)["status"], "verified")
        self.assertEqual(inspect_bundle(changed)["status"], "verified")
        compare_bundles(original, original, before_sha256=digest, after_sha256=digest)
        with self.assertRaises(WorkflowError):
            inspect_bundle(changed, expected_sha256=digest)
        for before, after in ((changed, original), (original, changed)):
            with self.subTest(before=before), self.assertRaises(WorkflowError):
                compare_bundles(before, after, before_sha256=digest, after_sha256=digest)
        cases = [
            (["inspect", str(original), "--sha256", digest], 0),
            (["inspect", str(changed), "--sha256", digest], 1),
            (["diff", str(original), str(original), "--before-sha256", digest, "--after-sha256", digest], 0),
            (["diff", str(changed), str(original), "--before-sha256", digest], 1),
            (["diff", str(original), str(changed), "--after-sha256", digest], 1),
            (["diff", str(original), str(original), "--after-sha256", "invalid"], 1),
        ]
        for args, code in cases:
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, "-m", "runledger", "bundle", *args, "--json"],
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stderr, b"")
                if code:
                    self.assertEqual(json.loads(result.stdout)["status"], "invalid")
                else:
                    self.assertIsInstance(json.loads(result.stdout), dict)

    def test_rejects_unsafe_duplicate_and_symlink_members(self):
        original, changed = self.root / "original.zip", self.root / "changed.zip"
        export_bundle(self.record["id"], original, self.root)
        symlink = zipfile.ZipInfo("logs/build.stdout")
        symlink.create_system = 3
        symlink.external_attr = 0o120777 << 16
        for extra in ((("../outside", b"bad"),), (("report.md", b"duplicate"),), ((symlink, b"target"),)):
            with self.subTest(extra=extra):
                self.rewrite(original, changed, extra=extra)
                with self.assertRaises(WorkflowError):
                    verify_bundle(changed)

    def test_rejects_inconsistent_summary_even_with_recomputed_hashes(self):
        original, changed = self.root / "original.zip", self.root / "changed.zip"
        export_bundle(self.record["id"], original, self.root, include_logs=True)
        with zipfile.ZipFile(original) as archive:
            summary = json.loads(archive.read("summary.json"))
        summary["tasks"][0]["outputs"] = {"../outside": "a" * 64}
        self.rewrite(original, changed, {"summary.json": json.dumps(summary).encode()}, update_manifest=True)
        with self.assertRaises(WorkflowError):
            verify_bundle(changed)

    def test_failed_and_legacy_runs_and_size_limits(self):
        manifest = self.root / "failed.json"
        manifest.write_text(json.dumps({"tasks": {"fail": {"argv": [sys.executable, "-c", "raise SystemExit(2)"]}}}))
        failed = run_workflow(load_workflow(manifest))
        archive = self.root / "failed.zip"
        export_bundle(failed["id"], archive, self.root, include_logs=True)
        self.assertEqual(verify_bundle(archive)["status"], "verified")
        record_path = self.root / ".runledger" / "runs" / failed["id"] / "record.json"
        failed.pop("events_file")
        failed.pop("planned_tasks")
        record_path.write_text(json.dumps(failed))
        legacy = self.root / "legacy.zip"
        export_bundle(failed["id"], legacy, self.root)
        self.assertFalse(verify_bundle(legacy)["includes_events"])
        with patch("runledger.bundle._MAX_MEMBER", 10), self.assertRaises(WorkflowError):
            export_bundle(self.record["id"], self.root / "too-large.zip", self.root)
        self.assertFalse((self.root / "too-large.zip").exists())
