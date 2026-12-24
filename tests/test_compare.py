import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from runledger.bundle import export_bundle
from runledger.compare import compare_bundles, compare_runs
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
             "--root", str(self.root), "--markdown"], capture_output=True, check=True,
        ).stdout.decode("utf-8")
        self.assertEqual(markdown, render_comparison(compare_runs(first["id"], second["id"], self.root)))
        invalid = subprocess.run(
            [sys.executable, "-m", "runledger", "diff", first["id"], second["id"], "--json", "--markdown"],
            capture_output=True,
        )
        self.assertNotEqual(invalid.returncode, 0)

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
        self.assertNotIn("secret-one", json.dumps(result))
        for format_flag in ("--json", "--markdown"):
            cli = subprocess.run([sys.executable, "-m", "runledger", "bundle", "diff", str(before), str(after), format_flag],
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
