import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from link_support import symlink
from runledger.audit import audit_state
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.storage import run_lock, storage_path


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.storage = storage_path(self.root)

    def run_example(self):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('ok')"],
                      "outputs": ["out"], "cache": True}
        }}), encoding="utf-8")
        return run_workflow(load_workflow(manifest))

    def test_empty_state_is_not_created(self):
        result = audit_state(self.root)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["counts"], {"runs": 0, "cache_entries": 0, "objects": 0})
        self.assertFalse(self.storage.exists())

    def test_valid_history_cache_and_objects(self):
        first = self.run_example()
        self.assertEqual(first["status"], "succeeded")
        before = {p.relative_to(self.storage): p.read_bytes() for p in self.storage.rglob("*") if p.is_file()}
        result = audit_state(self.root)
        after = {p.relative_to(self.storage): p.read_bytes() for p in self.storage.rglob("*") if p.is_file()}
        self.assertEqual(result, {"status": "ok", "counts": {"runs": 1, "cache_entries": 1, "objects": 1},
                                  "issues": []})
        self.assertEqual(before, after)

    def test_cached_runs_and_legacy_entries(self):
        self.run_example()
        second = run_workflow(load_workflow(self.root / "workflow.json"))
        self.assertEqual(second["tasks"][0]["status"], "cached")
        self.assertEqual(audit_state(self.root)["status"], "ok")
        cache = next((self.storage / "cache").glob("*.json"))
        entry = json.loads(cache.read_text())
        entry.pop("modes")
        cache.write_text(json.dumps(entry))
        digest = entry["outputs"]["out"]
        (self.storage / "objects" / digest[:2] / digest[2:]).unlink()
        self.assertEqual(audit_state(self.root)["status"], "ok")

    def test_detects_corrupt_and_missing_objects(self):
        record = self.run_example()
        digest = record["tasks"][0]["outputs"]["out"]
        obj = self.storage / "objects" / digest[:2] / digest[2:]
        obj.write_text("changed")
        self.assertEqual([i["code"] for i in audit_state(self.root)["issues"]], ["corrupt_object"])
        obj.unlink()
        self.assertEqual([i["code"] for i in audit_state(self.root)["issues"]], ["missing_object"])

    def test_detects_broken_metadata_and_missing_logs(self):
        record = self.run_example()
        run = self.storage / "runs" / record["id"]
        (run / "build.stdout").unlink()
        cache = next((self.storage / "cache").glob("*.json"))
        entry = json.loads(cache.read_text())
        entry["run_id"] = "0" * 32
        cache.write_text(json.dumps(entry))
        codes = {i["code"] for i in audit_state(self.root)["issues"]}
        self.assertEqual(codes, {"missing_log", "orphan_cache"})
        (run / "record.json").write_text("{")
        self.assertIn("unreadable_json", {i["code"] for i in audit_state(self.root)["issues"]})

    def test_detects_truncated_logs_and_overlapping_attempt_ranges(self):
        manifest = self.root / "retry.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; p=Path('seen'); "
                     "old=p.exists(); p.touch(); print('attempt'); raise SystemExit(0 if old else 1)"],
            "retries": 1,
        }}}))
        record = run_workflow(load_workflow(manifest))
        run = self.storage / "runs" / record["id"]
        self.assertEqual(audit_state(self.root)["status"], "ok")
        log = run / "build.stdout"
        original = log.read_bytes()
        log.write_bytes(original[:2])
        self.assertIn("invalid_attempt_ranges", {i["code"] for i in audit_state(self.root)["issues"]})
        log.write_bytes(original)
        record["tasks"][0]["attempts"][1]["log_ranges"]["stdout"][0] = 0
        (run / "record.json").write_text(json.dumps(record))
        self.assertIn("invalid_attempt_ranges", {i["code"] for i in audit_state(self.root)["issues"]})

    def test_rejects_malformed_cache_and_unfinished_runs(self):
        record = self.run_example()
        path = self.storage / "runs" / record["id"] / "record.json"
        record["status"] = "running"
        path.write_text(json.dumps(record))
        cache = next((self.storage / "cache").glob("*.json"))
        cache.write_text('{"outputs": null}')
        codes = {i["code"] for i in audit_state(self.root)["issues"]}
        self.assertEqual(codes, {"unfinished_run", "invalid_cache"})

    def test_detects_unsafe_output_paths(self):
        record = self.run_example()
        path = self.storage / "runs" / record["id"] / "record.json"
        outputs = record["tasks"][0]["outputs"]
        outputs["../outside"] = outputs.pop("out")
        modes = record["tasks"][0]["output_modes"]
        modes["../outside"] = modes.pop("out")
        path.write_text(json.dumps(record))
        codes = {i["code"] for i in audit_state(self.root)["issues"]}
        self.assertIn("invalid_outputs", codes)
        self.assertIn("orphan_cache", codes)

    def test_checks_task_references_and_plan_without_event_journals(self):
        first = self.run_example()
        second = run_workflow(load_workflow(self.root / "workflow.json"))
        paths = [self.storage / "runs" / run["id"] / "record.json" for run in (first, second)]
        for run, path in zip((first, second), paths):
            run.pop("events_file")
            path.write_text(json.dumps(run))
        second["tasks"][0]["cached_from"] = "0" * 32
        paths[1].write_text(json.dumps(second))
        self.assertIn("invalid_task_reference", {i["code"] for i in audit_state(self.root)["issues"]})
        second["tasks"][0].update(status="resumed", resumed_from=first["id"])
        first["tasks"][0].update(status="resumed", resumed_from=second["id"])
        paths[0].write_text(json.dumps(first))
        paths[1].write_text(json.dumps(second))
        codes = [i["code"] for i in audit_state(self.root)["issues"]]
        self.assertEqual(codes.count("cyclic_task_reference"), 2)
        second["tasks"] = []
        paths[1].write_text(json.dumps(second))
        self.assertIn("inconsistent_plan", {i["code"] for i in audit_state(self.root)["issues"]})

    def test_does_not_follow_links_or_compete_with_active_run(self):
        record = self.run_example()
        log = self.storage / "runs" / record["id"] / "build.stdout"
        log.unlink()
        symlink(log, self.root / "out")
        self.assertIn("missing_log", {i["code"] for i in audit_state(self.root)["issues"]})
        with run_lock(self.storage):
            with self.assertRaisesRegex(WorkflowError, "otra ejecución"):
                audit_state(self.root)

    def test_cli_returns_nonzero_for_issues(self):
        record = self.run_example()
        (self.storage / "runs" / record["id"] / "record.json").write_text("{")
        result = subprocess.run([sys.executable, "-m", "runledger", "audit", "--root", str(self.root), "--json"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "issues")


if __name__ == "__main__":
    unittest.main()
