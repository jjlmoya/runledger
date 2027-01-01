import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from runledger.bundle import export_bundle
from runledger.compare import changed_tasks_only, compare_bundles, compare_runs
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.report import render_comparison
from runledger.storage import write_json


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.manifest = self.root / "flow.json"
        (self.root / "source").write_text("one")
        self.tasks = {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
            "inputs": ["source"], "outputs": ["out"], "env": {"TOKEN": "secret-one"},
        }}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps({"tasks": self.tasks}))

    def run_flow(self):
        return run_workflow(load_workflow(self.manifest))

    def test_reports_changed_inputs_and_environment_without_values(self):
        first = self.run_flow()
        (self.root / "source").write_text("two")
        self.tasks["build"]["env"]["TOKEN"] = "secret-two"
        self.save()
        second = self.run_flow()
        report = compare_runs(first["id"], second["id"], self.root)
        task = report["tasks"][0]
        self.assertEqual(task["change"], "changed")
        self.assertIn("environment", task["fields"])
        self.assertEqual(task["paths"]["inputs"], ["source"])
        self.assertEqual(task["paths"]["outputs"], ["out"])
        self.assertTrue(report["workflow"]["changed"])
        self.assertNotIn("secret-one", json.dumps(report))
        self.assertNotIn("secret-two", json.dumps(report))
        markdown = render_comparison(report)
        self.assertIn("source", markdown)
        self.assertIn("environment", markdown)
        self.assertNotIn("secret-one", markdown)
        self.assertNotIn("secret-two", markdown)

    def test_cli_json_diff(self):
        first = self.run_flow()
        second = self.run_flow()
        result = subprocess.run(
            [sys.executable, "-m", "runledger", "diff", first["id"], second["id"],
             "--root", str(self.root), "--json"], capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["tasks"][0]["change"], "unchanged")
        markdown = subprocess.run(
            [sys.executable, "-m", "runledger", "diff", first["id"], second["id"],
             "--root", str(self.root), "--markdown", "--language", "es"], capture_output=True, check=True,
        ).stdout.decode("utf-8")
        self.assertEqual(markdown, render_comparison(compare_runs(first["id"], second["id"], self.root)))
        invalid = subprocess.run(
            [sys.executable, "-m", "runledger", "diff", first["id"], second["id"], "--json", "--markdown"],
            capture_output=True,
        )
        self.assertNotEqual(invalid.returncode, 0)

    def test_changed_only_preserves_unknown_and_run_timing(self):
        comparison = {"tasks": [{"change": change} for change in
                                 ("unchanged", "unknown", "changed", "added", "removed")],
                      "timing": {"wall_delta_seconds": 1}}
        filtered = changed_tasks_only(comparison)
        self.assertEqual([task["change"] for task in filtered["tasks"]],
                         ["unknown", "changed", "added", "removed"])
        self.assertEqual(filtered["task_filter"], {"mode": "exclude_unchanged", "omitted": 1})
        self.assertEqual(filtered["timing"], comparison["timing"])
        self.assertEqual(len(comparison["tasks"]), 5)

    def test_changed_only_cli_reports_omitted_and_keeps_bundle_unknowns(self):
        first = self.run_flow()
        second = self.run_flow()
        expected = changed_tasks_only(compare_runs(first["id"], second["id"], self.root))
        command = [sys.executable, "-m", "runledger", "diff", first["id"], second["id"],
                   "--root", str(self.root), "--changed-only"]
        result = subprocess.run([*command, "--json"], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), expected)
        markdown = subprocess.run([*command, "--markdown", "--language", "en"], capture_output=True, check=True)
        self.assertIn("Unchanged tasks hidden: 1", markdown.stdout.decode())
        before, after = self.root / "before.zip", self.root / "after.zip"
        export_bundle(first["id"], before, self.root)
        export_bundle(second["id"], after, self.root)
        bundle = subprocess.run([sys.executable, "-m", "runledger", "bundle", "diff", str(before), str(after),
                                 "--changed-only", "--json"], capture_output=True, check=True)
        data = json.loads(bundle.stdout)
        self.assertEqual(data["tasks"][0]["change"], "unknown")
        self.assertEqual(data["task_filter"]["omitted"], 0)

    def test_failed_runs_compare_exit_codes_and_attempts_without_timing_noise(self):
        (self.root / "code").write_text("2")
        self.tasks = {"build": {"argv": [sys.executable, "-c",
            "from pathlib import Path; raise SystemExit(int(Path('code').read_text()))"], "retries": 1}}
        self.save()
        first = self.run_flow()
        (self.root / "code").write_text("3")
        second = self.run_flow()
        task = compare_runs(first["id"], second["id"], self.root)["tasks"][0]
        self.assertEqual(first["tasks"][0]["fingerprint"], second["tasks"][0]["fingerprint"])
        self.assertEqual(task["change"], "changed")
        self.assertIn("returncode", task["fields"])
        self.assertIn("attempts", task["fields"])
        self.assertEqual(task["outcomes"]["before"]["returncode"], 2)
        self.assertEqual(task["outcomes"]["after"]["returncode"], 3)
        self.assertEqual(len(task["outcomes"]["after"]["attempts"]), 2)
        report = render_comparison(compare_runs(first["id"], second["id"], self.root), language="en")
        self.assertIn("| returncode | 2 | 3 |", report)
        before, after = self.root / "before.zip", self.root / "after.zip"
        export_bundle(first["id"], before, self.root)
        export_bundle(second["id"], after, self.root)
        portable = compare_bundles(before, after)
        self.assertIn("returncode", portable["tasks"][0]["fields"])
        self.assertIn("attempts", portable["tasks"][0]["fields"])
        self.assertIn("| returncode | 2 | 3 |", render_comparison(portable, language="en"))
        third = self.run_flow()
        same = compare_runs(second["id"], third["id"], self.root)["tasks"][0]
        self.assertEqual(same["change"], "unchanged")
        self.assertNotIn("outcomes", same)

    def test_planned_but_unrecorded_tasks_are_not_added_or_removed(self):
        (self.root / "code").write_text("1")
        self.tasks = {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; raise SystemExit(int(Path('code').read_text()))"]},
            "publish": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["build"]},
        }
        self.save()
        failed = self.run_flow()
        self.assertEqual([task["name"] for task in failed["tasks"]], ["build"])
        (self.root / "code").write_text("0")
        succeeded = self.run_flow()
        before, after = self.root / "before.zip", self.root / "after.zip"
        export_bundle(failed["id"], before, self.root)
        export_bundle(succeeded["id"], after, self.root)
        for result in (compare_runs(failed["id"], succeeded["id"], self.root), compare_bundles(before, after)):
            task = next(task for task in result["tasks"] if task["name"] == "publish")
            self.assertEqual(task["change"], "changed")
            self.assertEqual(task["before_status"], "not_recorded")
            self.assertEqual(task["after_status"], "succeeded")
        for result in (compare_runs(succeeded["id"], failed["id"], self.root), compare_bundles(after, before)):
            task = next(task for task in result["tasks"] if task["name"] == "publish")
            self.assertEqual(task["change"], "changed")
            self.assertEqual(task["after_status"], "not_recorded")
        task = next(task for task in compare_runs(failed["id"], failed["id"], self.root)["tasks"]
                    if task["name"] == "publish")
        self.assertEqual(task["change"], "unknown")

    def test_timing_is_shared_by_json_and_bilingual_markdown(self):
        first = self.run_flow()
        self.tasks["other"] = {"argv": [sys.executable, "-c", "pass"]}
        self.save()
        second = self.run_flow()
        for record, seconds in ((first, 2.0), (second, 3.5)):
            record["tasks"][0]["elapsed_seconds"] = seconds
            write_json(self.root / ".runledger" / "runs" / record["id"] / "record.json", record)
        result = compare_runs(first["id"], second["id"], self.root)
        timing = {row["name"]: row for row in result["timing"]["tasks"]}
        self.assertEqual(timing["build"]["delta_seconds"], 1.5)
        self.assertIsNone(timing["other"]["delta_seconds"])
        english = render_comparison(result, language="en")
        self.assertIn("## Timing changes", english)
        self.assertIn("| build | 2 | 3.5 | +1.5 |", english)
        result["timing"]["tasks"][0]["name"] = "other|<script>"
        self.assertIn(r"other\|&lt;script&gt;", render_comparison(result, language="en"))
        self.assertIn("## Cambios de duración", render_comparison(result))
        self.assertNotIn("secret-one", english)

    def test_running_records_omit_timing_comparison(self):
        first = self.run_flow()
        first["status"] = "running"
        write_json(self.root / ".runledger" / "runs" / first["id"] / "record.json", first)
        result = compare_runs(first["id"], first["id"], self.root)
        self.assertIsNone(result["timing"])
        self.assertNotIn("Cambios de duración", render_comparison(result))

    def test_portable_comparison_includes_recorded_execution_context(self):
        self.tasks["publish"] = {"argv": [sys.executable, "-c", "pass"]}
        self.save()
        first = self.run_flow()
        self.tasks["publish"]["depends_on"] = ["build"]
        self.save()
        alternate = self.root / "alternate.json"
        alternate.write_bytes(self.manifest.read_bytes())
        second = run_workflow(load_workflow(alternate), use_cache=False, jobs=2)
        before, after = self.root / "before.zip", self.root / "after.zip"
        export_bundle(first["id"], before, self.root)
        export_bundle(second["id"], after, self.root)
        (self.root / ".runledger").rename(self.root / "hidden")
        result = compare_bundles(before, after)
        self.assertEqual(set(result["run_fields"]), {"jobs", "workflow_file", "task_dependencies", "options"})
        self.assertEqual(result["context_changes"]["task_dependencies"], ["publish"])
        self.assertEqual(result["context_changes"]["options"], ["use_cache"])
        self.assertEqual(result["context_values"]["task_dependencies"]["publish"], {"before": [], "after": ["build"]})
        self.assertEqual(result["context_values"]["options"]["use_cache"], {"before": True, "after": False})
        self.assertEqual(result["context_values"]["workflow_file"], {"before": "flow.json", "after": "alternate.json"})
        self.assertFalse(result["workflow"]["available"])
        markdown = render_comparison(result, language="en")
        self.assertIn(r"task\_dependencies · publish · [] → build", markdown)
        self.assertIn(r"options · use\_cache · true → false", markdown)
        self.assertIn("flow.json → alternate.json", markdown)
        self.assertNotIn("secret-one", json.dumps(result))
        self.assertEqual(compare_bundles(before, before)["run_fields"], [])

    def test_compare_verified_bundles_without_local_history(self):
        first = self.run_flow()
        (self.root / "source").write_text("two")
        self.tasks["other"] = {"argv": [sys.executable, "-c", "pass"]}
        self.save()
        second = self.run_flow()
        before, after = self.root / "before.zip", self.root / "after.zip"
        export_bundle(first["id"], before, self.root)
        export_bundle(second["id"], after, self.root)
        (self.root / ".runledger").rename(self.root / "hidden")
        result = compare_bundles(before, after)
        self.assertEqual(result["tasks"][0]["change"], "changed")
        self.assertIn("fingerprint", result["tasks"][0]["fields"])
        self.assertEqual(result["tasks"][0]["paths"]["outputs"], ["out"])
        self.assertEqual(result["tasks"][1]["change"], "added")
        self.assertEqual(compare_bundles(after, before)["tasks"][1]["change"], "removed")
        self.assertEqual(compare_bundles(before, before)["tasks"][0]["change"], "unknown")
        self.assertFalse(result["workflow"]["available"])
        self.assertEqual(result["timing_comparability"]["reason"], "different_tasks")
        self.assertIsNotNone(result["timing"]["wall_delta_seconds"])
        self.assertIn("Timing conditions are not comparable", render_comparison(result, language="en"))
        same = compare_bundles(before, before)
        self.assertTrue(same["timing_comparability"]["comparable"])
        self.assertEqual(same["timing"]["wall_delta_seconds"], 0)
        self.assertEqual(same["timing"]["tasks"][0]["delta_seconds"], 0)
        self.assertNotIn("secret-one", json.dumps(result))
        for format_flag in ("--json", "--markdown"):
            cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "diff", str(before), str(after), format_flag, "--language", "es"],
                                 capture_output=True, check=True, timeout=10)
            if format_flag == "--json":
                self.assertEqual(json.loads(cli.stdout), result)
            else:
                self.assertEqual(cli.stdout.decode("utf-8"), render_comparison(result))
        after.write_bytes(b"invalid")
        with self.assertRaises(WorkflowError):
            compare_bundles(before, after)
        invalid = subprocess.run([sys.executable, "-m", "runledger", "bundle", "diff", str(before), str(after), "--json"],
                                 capture_output=True, timeout=10)
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["status"], "invalid")
        self.assertEqual(invalid.stderr, b"")

    def test_markdown_escapes_untrusted_names_and_paths(self):
        result = {
            "before": "a", "after": "b", "workflow": {"available": False}, "run_fields": [],
            "tasks": [{"name": "x|<script>\n# title", "change": "unknown", "before_status": None,
                       "after_status": "ok", "fields": [], "paths": {"inputs": ["[link](x)|file"]},
                       "provenance_unavailable": ["before"]}],
        }
        markdown = render_comparison(result)
        self.assertIn(r"x\|&lt;script&gt; \# title", markdown)
        self.assertIn(r"\[link\](x)\|file", markdown)
        self.assertIn("Procedencia incompleta", markdown)
        self.assertIn("Sin datos suficientes", markdown)

    def test_added_removed_and_legacy_provenance(self):
        first = self.run_flow()
        self.tasks["other"] = {"argv": [sys.executable, "-c", "pass"]}
        self.save()
        second = self.run_flow()
        report = compare_runs(first["id"], second["id"], self.root)
        self.assertEqual(report["tasks"][1]["change"], "added")
        self.assertEqual(compare_runs(second["id"], first["id"], self.root)["tasks"][1]["change"], "removed")
        record_path = self.root / ".runledger" / "runs" / first["id"] / "record.json"
        del first["tasks"][0]["provenance"]
        write_json(record_path, first)
        task = compare_runs(first["id"], first["id"], self.root)["tasks"][0]
        self.assertEqual(task["change"], "unknown")
        self.assertEqual(task["provenance_unavailable"], ["before", "after"])


if __name__ == "__main__":
    unittest.main()
