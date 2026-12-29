import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from runledger.audit import audit_state
from runledger.control import cancel_run
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.pins import set_pin
from runledger.retention import prune_runs
from runledger.storage import history, write_json


class RetentionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True},
            "plain": {"argv": [sys.executable, "-c", "pass"]},
        }}), encoding="utf-8")
        self.workflow = load_workflow(manifest)
        self.runs = self.root / ".runledger" / "runs"

    def run_task(self, name):
        result = run_workflow(self.workflow, [name])
        self.assertEqual(result["status"], "succeeded")
        return result["id"]

    def test_preview_apply_and_preserve_cache_origins(self):
        old = self.run_task("plain")
        origin = self.run_task("build")
        cached = self.run_task("build")
        preview = prune_runs(self.root, keep=1)
        self.assertEqual(preview["removed"], [old])
        self.assertEqual(set(preview["retained"]), {origin, cached})
        self.assertTrue((self.runs / old).exists())
        result = prune_runs(self.root, keep=1, apply=True)
        self.assertEqual(result["removed"], [old])
        self.assertFalse((self.runs / old).exists())
        self.assertTrue((self.runs / origin).exists())
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertEqual(run_workflow(self.workflow, ["build"])["tasks"][0]["status"], "cached")

    def test_age_limit_preserves_recent_and_referenced_runs(self):
        origin = self.run_task("build")
        old = self.run_task("plain")
        cached = self.run_task("build")
        boundary = self.run_task("plain")
        newest = self.run_task("plain")
        set_pin(cached, self.root)
        cutoff = datetime.fromisoformat(json.loads((self.runs / boundary / "record.json").read_text())["started_at"])
        with patch("runledger.retention.datetime", wraps=datetime) as clock:
            clock.now.return_value = cutoff + timedelta(days=1)
            preview = prune_runs(self.root, keep=1, older_than_days=1)
            self.assertEqual(preview["cutoff"], cutoff.isoformat())
            self.assertEqual(preview["removed"], [old])
            self.assertEqual(set(preview["retained"]), {origin, cached, boundary, newest})
            result = prune_runs(self.root, keep=1, older_than_days=1, apply=True)
        self.assertEqual(result["removed"], [old])
        self.assertFalse((self.runs / old).exists())
        self.assertTrue((self.runs / origin).exists())
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_age_limit_validation_and_cli(self):
        for days in (0, -1, True, 1.5, 10 ** 30):
            with self.subTest(days=days), self.assertRaises(WorkflowError):
                prune_runs(self.root, keep=1, older_than_days=days)
        self.run_task("plain")
        self.run_task("plain")
        command = [sys.executable, "-m", "runledger", "prune-runs", "--root", str(self.root), "--keep", "1", "--json"]
        cli = subprocess.run([*command, "--older-than-days", "30"], capture_output=True, check=True)
        preview = json.loads(cli.stdout)
        self.assertEqual(preview["older_than_days"], 30)
        self.assertEqual(preview["removed"], [])
        self.assertEqual(len(preview["retained"]), 2)
        self.assertEqual(subprocess.run([*command, "--older-than-days", "0"], capture_output=True).returncode, 2)

    def test_invalid_reference_and_unknown_files_prevent_deletion(self):
        old = self.run_task("plain")
        self.run_task("build")
        cached = self.run_task("build")
        record_path = self.runs / cached / "record.json"
        original = json.loads(record_path.read_text(encoding="utf-8"))
        damaged = json.loads(record_path.read_text(encoding="utf-8"))
        damaged["tasks"][0]["cached_from"] = "f" * 32
        write_json(record_path, damaged)
        self.assertIn("invalid_task_reference", {issue["code"] for issue in audit_state(self.root)["issues"]})
        with self.assertRaisesRegex(WorkflowError, "audit"):
            prune_runs(self.root, keep=1, apply=True)
        self.assertTrue((self.runs / old).exists())
        write_json(record_path, original)
        (self.runs / old / "notes.txt").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "desconocidos"):
            prune_runs(self.root, keep=1, apply=True)
        self.assertTrue((self.runs / old / "notes.txt").exists())

    def test_failed_staging_rolls_back_moved_runs(self):
        identifiers = [self.run_task("plain") for _ in range(3)]
        replace = os.replace
        calls = 0

        def fail_second(source, destination):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated failure")
            return replace(source, destination)

        with patch("runledger.retention.os.replace", side_effect=fail_second), self.assertRaisesRegex(WorkflowError, "revirtieron"):
            prune_runs(self.root, keep=1, apply=True)
        self.assertTrue(all((self.runs / identifier).is_dir() for identifier in identifiers))
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_retains_transitive_resume_references(self):
        manifest = self.root / "workflow.json"
        config = json.loads(manifest.read_text(encoding="utf-8"))
        config["tasks"]["finish"] = {"argv": [sys.executable, "-c", "raise SystemExit(1)"], "depends_on": ["build"]}
        manifest.write_text(json.dumps(config), encoding="utf-8")
        self.workflow = workflow = load_workflow(manifest)
        old = self.run_task("plain")
        first = run_workflow(workflow, ["finish"])
        second = run_workflow(workflow, ["finish"], resume=first["id"])
        third = run_workflow(workflow, ["finish"], resume=second["id"])
        self.assertEqual(third["tasks"][0]["status"], "resumed")
        result = prune_runs(self.root, keep=1, apply=True)
        self.assertEqual(result["removed"], [old])
        self.assertEqual(set(result["retained"]), {first["id"], second["id"], third["id"]})
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_cli_and_invalid_keep(self):
        self.assertEqual(prune_runs(self.root, keep=1)["removed"], [])
        self.assertFalse(self.runs.parent.exists())
        for keep in (0, -1, True):
            with self.assertRaises(WorkflowError):
                prune_runs(self.root, keep=keep)
        self.run_task("plain")
        self.run_task("plain")
        cli = subprocess.run([sys.executable, "-m", "runledger", "prune-runs", "--root", str(self.root),
                              "--keep", "1", "--json"], check=True, capture_output=True, text=True, timeout=10)
        result = json.loads(cli.stdout)
        self.assertFalse(result["applied"])
        self.assertEqual(len(result["removed"]), 1)

    def test_removes_cancelled_runs_with_empty_request_marker(self):
        manifest = self.root / "slow.json"
        manifest.write_text(json.dumps({"tasks": {"slow": {"argv": [sys.executable, "-c",
            "import time; from pathlib import Path; Path('started').touch(); time.sleep(20)"]}}}), encoding="utf-8")
        process = subprocess.Popen([sys.executable, "-m", "runledger", "run", str(manifest), "--json"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 8
            while not (self.root / "started").exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue((self.root / "started").exists())
            identifier = history(self.root)[0]["id"]
            cancel_run(identifier, self.root)
            process.communicate(timeout=6)
            self.assertEqual(process.returncode, 130)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.run_task("plain")
        self.assertIn(identifier, prune_runs(self.root, keep=1, apply=True)["removed"])
        self.assertFalse((self.runs / identifier).exists())
