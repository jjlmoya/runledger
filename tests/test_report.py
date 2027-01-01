import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from runledger.engine import run_workflow
from runledger.bundle import export_bundle, verify_bundle
from runledger.compare import compare_runs
from runledger.fingerprint import digest_file
from runledger.graph import render_run_mermaid
from runledger.html_report import render_html_record, render_html_report
from runledger.model import load_workflow
from runledger.report import render_comparison, render_report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "source").write_text("input")
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "first": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; print('stdout-secret'); Path('out').write_text('ok')",
                         "argument-secret"],
                "inputs": ["source"], "outputs": ["out"], "env": {"TOKEN": "env-secret"}, "cache": True,
            },
            "second": {
                "argv": [sys.executable, "-c", "from pathlib import Path; Path('final').write_text('done')"],
                "depends_on": ["first"], "inputs": ["out"], "outputs": ["final"],
            },
        }}), encoding="utf-8")
        self.record = run_workflow(load_workflow(manifest))
        self.path = self.root / ".runledger" / "runs" / self.record["id"] / "record.json"

    def test_markdown_graph_shows_recorded_outcomes_without_secrets(self):
        plain = render_report(self.record["id"], self.root, language="en")
        report = render_report(self.record["id"], self.root, language="en", include_graph=True)
        self.assertNotIn("```mermaid", plain)
        self.assertIn("## Execution graph\n\n```mermaid\nflowchart LR", report)
        self.assertIn('n0["first<br/>Succeeded"]', report)
        self.assertIn("n0 --> n1", report)
        self.assertNotIn("env-secret", report)
        self.assertNotIn("stdout-secret", report)
        cli = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"], "--root", str(self.root),
                              "--language", "en", "--graph"], capture_output=True, check=True)
        self.assertEqual(cli.stdout.decode(), report)
        for flag in ("--html", "--junit"):
            cli = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"], "--graph", flag],
                                 capture_output=True)
            self.assertEqual(cli.returncode, 2)

    def test_graph_handles_failed_and_incomplete_records_safely(self):
        record = {**self.record, "status": "failed", "tasks": [{"name": "first", "status": "failed"}]}
        graph = render_run_mermaid(record, language="es")
        self.assertIn('n0["first<br/>Fallida"]', graph)
        self.assertIn('n1["second<br/>Sin ejecutar"]', graph)
        self.assertIn("class n0 failure;", graph)
        self.assertIn("class n1 pending;", graph)
        for invalid in ({**record, "task_dependencies": None},
                        {**record, "tasks": [{"name": "first", "status": {}}]},
                        {**record, "planned_tasks": ["bad\"\ncode"], "task_dependencies": {"bad\"\ncode": []}},
                        {**record, "status": "succeeded"}):
            self.assertIsNone(render_run_mermaid(invalid))

    def test_report_contains_evidence_without_commands_or_logs(self):
        report = render_report(self.record["id"][:8], self.root)
        self.assertIn(self.record["id"], report)
        self.assertIn(self.record["workflow"]["sha256"], report)
        self.assertIn(digest_file(self.root / "source"), report)
        self.assertIn(digest_file(self.root / "final"), report)
        self.assertIn(self.record["tasks"][0]["fingerprint"], report)
        self.assertIn("#### Dependencias", report)
        self.assertIn("#### Entradas", report)
        self.assertIn("#### Salidas", report)
        for secret in ("argument-secret", "env-secret", "stdout-secret", "TOKEN", str(self.root)):
            self.assertNotIn(secret, report)
        result = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"],
                                 "--root", str(self.root), "--language", "es"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, report)

    def test_html_report_is_portable_and_excludes_sensitive_data(self):
        report = render_html_report(self.record["id"], self.root, language="en")
        self.assertIn("<!doctype html>", report)
        self.assertIn("Runledger execution report", report)
        self.assertIn("<svg", report)
        self.assertIn(self.record["tasks"][0]["fingerprint"], report)
        self.assertIn(digest_file(self.root / "final"), report)
        for secret in ("argument-secret", "env-secret", "stdout-secret", "TOKEN", str(self.root)):
            self.assertNotIn(secret, report)
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        result = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"],
                                 "--root", str(self.root), "--html", "--language", "en"],
                                env=env, capture_output=True, check=True)
        self.assertEqual(result.stdout.decode("utf-8"), report)

    def test_html_report_includes_accessible_dependency_graph(self):
        report = render_html_report(self.record["id"], self.root, language="en")
        self.assertIn("<h2>Execution graph</h2>", report)
        self.assertIn('class="dependency-graph" role="img" aria-label="Execution graph"', report)
        self.assertIn("<title>first · Succeeded</title>", report)
        self.assertIn("<title>second · Succeeded</title>", report)
        self.assertIn('marker-end="url(#critical-arrow)"', report)
        self.assertIn("Critical path ·", report)
        self.assertNotIn("env-secret", report)
        record = {**self.record, "task_dependencies": None}
        self.assertIn("Execution graph unavailable", render_html_record(record, language="en"))
        record = {**self.record, "tasks": [{**self.record["tasks"][0], "name": "<script>"}]}
        report = render_html_record(record, language="en")
        self.assertIn("Execution graph unavailable", report)
        self.assertNotIn("<script>", report)

    def test_html_graph_limits_size_and_shows_unstarted_tasks(self):
        record = {**self.record, "status": "failed", "tasks": [{"name": "first", "status": "failed"}]}
        report = render_html_record(record, language="en")
        self.assertIn("<title>first · Failed</title>", report)
        self.assertIn("<title>second · Not run</title>", report)
        names = [f"task{i}" for i in range(201)]
        record = {**self.record, "planned_tasks": names, "task_dependencies": {name: [] for name in names},
                  "tasks": [{"name": name, "status": "succeeded"} for name in names]}
        self.assertIn("Execution graph unavailable", render_html_record(record, language="en"))

    def test_html_graph_highlights_only_measured_critical_chain(self):
        names = ["start", "fast", "slow", "finish"]
        graph = {"start": [], "fast": ["start"], "slow": ["start"], "finish": ["fast", "slow"]}
        tasks = [{"name": name, "status": "succeeded", "elapsed_seconds": seconds}
                 for name, seconds in zip(names, (1, 2, 5, 1))]
        record = {**self.record, "planned_tasks": names, "task_dependencies": graph, "tasks": tasks}
        report = render_html_record(record, language="en")
        self.assertIn("Critical path · 7 s · start → slow → finish", report)
        self.assertEqual(report.count('marker-end="url(#critical-arrow)"'), 2)
        self.assertEqual(report.count('marker-end="url(#dependency-arrow)"'), 2)
        mermaid = render_run_mermaid(record, language="en")
        self.assertIn("class n0,n2,n3 critical;", mermaid)
        self.assertIn("linkStyle 1,3 stroke:#ad7100,stroke-width:3px;", mermaid)
        self.assertNotIn("class n1 critical;", mermaid)
        tasks[2]["elapsed_seconds"] = None
        report = render_html_record(record, language="en")
        self.assertNotIn("Critical path ·", report)
        self.assertNotIn('marker-end="url(#critical-arrow)"', report)
        self.assertNotIn("critical", render_run_mermaid(record, language="en"))

    def test_interruption_reason_is_localized_and_allowlisted(self):
        manifest = self.root / "slow.json"
        manifest.write_text(json.dumps({"tasks": {"slow": {"argv": [sys.executable, "-c", "import time; time.sleep(10)"]}}}))
        record = run_workflow(load_workflow(manifest), run_timeout=0.3)
        for language, label in (("en", "Run time limit reached"), ("es", "Límite global agotado")):
            self.assertIn(label, render_report(record["id"], self.root, language=language))
            self.assertIn(label, render_html_report(record["id"], self.root, language=language))
        record["interruption"] = "secret-unknown-reason"
        self.assertNotIn("secret-unknown-reason", render_html_record(record, language="en"))

    def test_html_failure_diagnosis_is_localized_and_omits_local_details(self):
        manifest = self.root / "failed.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "pass", "private-argument"],
                      "inputs": ["private-input.csv"], "env": {"TOKEN": "private-value"}},
            "publish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }}))
        record = run_workflow(load_workflow(manifest), keep_going=True)
        for language, heading, check in (("en", "Failure diagnosis", "Check the task&#x27;s input file paths"),
                                         ("es", "Diagnóstico de fallos", "Comprueba las rutas de entrada")):
            report = render_html_report(record["id"], self.root, language=language)
            self.assertIn(f"<h2>{heading}</h2>", report)
            self.assertIn(check, report)
            for secret in ("private-argument", "private-value", "private-input.csv", str(self.root)):
                self.assertNotIn(secret, report)
        self.assertNotIn("Failure diagnosis", render_html_report(self.record["id"], self.root, language="en"))

    def test_html_report_escapes_record_values_and_handles_missing_timeline(self):
        attack = '</span><script>alert("x")</script>'
        record = {"id": attack, "status": attack, "tasks": [{"name": attack, "status": attack,
                  "outputs": {attack: "not-a-digest"}, "argv": ["private-command"]}]}
        report = render_html_record(record, language="es")
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []
            def handle_starttag(self, tag, attrs):
                self.tags.append(tag)
        parser = Tags()
        parser.feed(report)
        self.assertNotIn("script", parser.tags)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("Línea temporal no disponible", report)
        self.assertNotIn("private-command", report)
        with self.assertRaises(ValueError):
            render_html_record(record, language="fr")

    def test_report_is_utf8_even_with_a_legacy_stdout_encoding(self):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "cp1252"
        result = subprocess.run([sys.executable, "-m", "runledger", "report", self.record["id"],
                                 "--root", str(self.root), "--language", "es"], capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode("utf-8"), render_report(self.record["id"], self.root))

    def test_english_reports_comparisons_and_bundles(self):
        identifier = self.record["id"]
        report = render_report(identifier, self.root, language="en")
        for heading in ("# Runledger execution report", "## Tasks", "#### Dependencies",
                        "#### Inputs", "#### Outputs", "| Path | SHA-256 | Permissions |"):
            self.assertIn(heading, report)
        self.assertNotIn("env-secret", report)
        self.assertNotIn("stdout-secret", report)
        cli = [sys.executable, "-m", "runledger"]
        output = subprocess.run([*cli, "report", identifier, "--root", str(self.root), "--language", "en"],
                                capture_output=True, check=True).stdout.decode("utf-8")
        self.assertEqual(output, report)
        second = run_workflow(load_workflow(self.root / "flow.json"))
        comparison = render_comparison(compare_runs(identifier, second["id"], self.root), language="en")
        self.assertIn("# Runledger run comparison", comparison)
        self.assertIn("| Task | Change | Before | After | Changed fields |", comparison)
        output = subprocess.run([*cli, "diff", identifier, second["id"], "--root", str(self.root),
                                 "--markdown", "--language", "en"], capture_output=True, check=True)
        self.assertEqual(output.stdout.decode("utf-8"), comparison)
        bundle = self.root / "english.zip"
        export_bundle(identifier, bundle, self.root, language="en")
        self.assertEqual(verify_bundle(bundle)["status"], "verified")
        with zipfile.ZipFile(bundle) as archive:
            self.assertEqual(archive.read("report.md").decode("utf-8"), report)
        with self.assertRaises(ValueError):
            render_report(identifier, self.root, language="fr")
        with self.assertRaises(ValueError):
            render_comparison(compare_runs(identifier, second["id"], self.root), language="fr")

    def test_escapes_markdown_and_handles_legacy_provenance(self):
        first = self.record["tasks"][0]
        first["provenance"]["inputs"] = {"<script>|\n# injected\x1b": "a" * 64}
        self.record["tasks"][1].pop("provenance")
        self.path.write_text(json.dumps(self.record), encoding="utf-8")
        report = render_report(self.record["id"], self.root)
        self.assertIn("&lt;script&gt;\\|", report)
        self.assertIn("\\# injected", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("\x1b", report)
        self.assertNotIn("\n# injected", report)

    def test_unknown_run_returns_usage_error(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "report", "ffff",
                                 "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown run: ffff", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_report_includes_attempts_without_extra_fields(self):
        self.record["tasks"][0]["attempts"] = [
            {"number": 1, "status": "failed", "returncode": 7, "elapsed_seconds": 0.2, "secret": "hidden"},
            {"number": 2, "status": "succeeded", "returncode": 0, "elapsed_seconds": 0.1},
        ]
        self.path.write_text(json.dumps(self.record), encoding="utf-8")
        report = render_report(self.record["id"], self.root)
        self.assertIn("#### Intentos", report)
        self.assertIn("| 1 | failed | 7 | 0.2 |", report)
        self.assertIn("| 2 | succeeded | 0 | 0.1 |", report)
        self.assertNotIn("hidden", report)


if __name__ == "__main__":
    unittest.main()
