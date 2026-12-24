import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.artifacts import ArtifactStore
from runledger.audit import audit_state
from runledger.engine import run_workflow
from runledger.fingerprint import digest_file
from runledger.maintenance import prune_artifacts
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow
from runledger.storage import run_lock, storage_path, write_json


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.storage = storage_path(self.root)
        self.store = ArtifactStore(self.storage)

    def put(self, content):
        source = self.root / "source"
        source.write_text(content)
        digest = digest_file(source)
        self.store.put(source, digest)
        return digest

    def record(self, tasks, status="succeeded"):
        identifier = "a" * 32
        directory = self.storage / "runs" / identifier
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "record.json"
        write_json(path, {"id": identifier, "status": status, "started_at": "2026-01-01", "tasks": tasks})
        return path

    def test_preview_and_apply_preserve_history_and_cache_references(self):
        history_digest = self.put("history")
        cache_digest = self.put("cache")
        orphan = self.put("orphan")
        self.record([
            {"name": "history", "status": "succeeded", "outputs": {"out": history_digest}},
            {"name": "cached", "status": "succeeded", "fingerprint": "b" * 64,
             "outputs": {"out": cache_digest}},
        ])
        cache = self.storage / "cache"
        cache.mkdir()
        write_json(cache / (("b" * 64) + ".json"),
                   {"run_id": "a" * 32, "outputs": {"out": cache_digest}})
        preview = prune_artifacts(self.root)
        self.assertEqual(preview["files"], [orphan])
        self.assertTrue(self.store.contains(orphan))
        applied = prune_artifacts(self.root, apply=True)
        self.assertEqual(applied["files"], [orphan])
        self.assertFalse(self.store.contains(orphan))
        self.assertTrue(self.store.contains(history_digest))
        self.assertTrue(self.store.contains(cache_digest))

    def test_corrupt_metadata_prevents_deletion(self):
        orphan = self.put("orphan")
        cache = self.storage / "cache"
        cache.mkdir()
        (cache / (("b" * 64) + ".json")).write_text("{")
        with self.assertRaises(WorkflowError):
            prune_artifacts(self.root, apply=True)
        self.assertTrue(self.store.contains(orphan))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Requiere tuberías POSIX")
    def test_special_metadata_files_are_rejected_without_reading(self):
        orphan = self.put("orphan")
        cache = self.storage / "cache"
        cache.mkdir()
        os.mkfifo(cache / (("b" * 64) + ".json"))
        with self.assertRaisesRegex(WorkflowError, "archivo regular"):
            prune_artifacts(self.root, apply=True)
        self.assertTrue(self.store.contains(orphan))

    def test_incomplete_or_inconsistent_history_prevents_deletion(self):
        digest = self.put("referenced")
        orphan = self.put("orphan")
        task = {"name": "build", "status": "succeeded", "fingerprint": "b" * 64,
                "outputs": {"out": digest}, "provenance": {"outputs": ["out"]}}
        for tasks, status in (
            ([], "succeeded"),
            ([task], "running"),
            ([dict(task, status="failed")], "succeeded"),
            ([dict(task, status="running")], "failed"),
            ([task, task], "succeeded"),
            ([dict(task, outputs={})], "succeeded"),
            ([dict(task, provenance="damaged")], "succeeded"),
            ([dict(task, provenance={})], "succeeded"),
        ):
            with self.subTest(tasks=tasks, status=status):
                self.record(tasks, status)
                with self.assertRaises(WorkflowError):
                    prune_artifacts(self.root, apply=True)
                self.assertTrue(self.store.contains(orphan))
                self.assertTrue(self.store.contains(digest))

    def test_real_cached_runs_remain_prunable(self):
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True}
        }}))
        workflow = load_workflow(manifest)
        first = run_workflow(workflow)
        second = run_workflow(workflow)
        self.assertEqual(second["tasks"][0]["status"], "cached")
        digest = first["tasks"][0]["outputs"]["out"]
        orphan = self.put("orphan")
        self.assertEqual(audit_state(self.root)["status"], "ok")
        self.assertEqual(prune_artifacts(self.root, apply=True)["files"], [orphan])
        self.assertTrue(self.store.contains(digest))

    def test_valid_but_altered_cache_modes_block_audit_and_pruning(self):
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True}
        }}))
        workflow = load_workflow(manifest)
        run_workflow(workflow)
        orphan = self.put("orphan")
        cache = next((self.storage / "cache").glob("*.json"))
        entry = json.loads(cache.read_text())
        entry["modes"]["out"] ^= 0o100
        cache.write_text(json.dumps(entry))
        self.assertIn("inconsistent_cache_modes", {issue["code"] for issue in audit_state(self.root)["issues"]})
        with self.assertRaises(WorkflowError):
            prune_artifacts(self.root, apply=True)
        self.assertTrue(self.store.contains(orphan))
        (self.root / "out").unlink()
        preview = preview_workflow(workflow, restore=True)[0]
        self.assertEqual((preview["status"], preview["reason"]), ("execute", "invalid_entry"))
        result = run_workflow(workflow, restore=True)["tasks"][0]
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["cache"]["reason"], "invalid_entry")

    def test_audit_identifies_inconsistent_declared_outputs(self):
        digest = self.put("referenced")
        path = self.record([{"name": "build", "status": "succeeded", "outputs": {},
                             "provenance": {"outputs": ["out"]}}])
        self.assertIn("inconsistent_outputs", {item["code"] for item in audit_state(self.root)["issues"]})
        with self.assertRaises(WorkflowError):
            prune_artifacts(self.root, apply=True)
        self.assertTrue(path.exists())
        self.assertTrue(self.store.contains(digest))

    def test_orphan_or_invalid_cache_prevents_deletion(self):
        digest = self.put("referenced")
        orphan = self.put("orphan")
        self.record([{"name": "build", "status": "succeeded", "fingerprint": "b" * 64,
                      "outputs": {"out": digest}}])
        cache = self.storage / "cache"
        cache.mkdir()
        path = cache / (("b" * 64) + ".json")
        for entry in (
            {"run_id": "c" * 32, "outputs": {"out": digest}},
            {"run_id": "a" * 32, "outputs": {"out": digest}, "modes": {"out": -1}},
            {"run_id": "a" * 32, "outputs": {}},
        ):
            with self.subTest(entry=entry):
                write_json(path, entry)
                with self.assertRaises(WorkflowError):
                    prune_artifacts(self.root, apply=True)
                self.assertTrue(self.store.contains(orphan))

    def test_respects_lock_and_does_not_create_empty_state(self):
        self.assertEqual(prune_artifacts(self.root)["files"], [])
        self.assertFalse(self.storage.exists())
        with run_lock(self.storage):
            with self.assertRaisesRegex(WorkflowError, "otra ejecución"):
                prune_artifacts(self.root, apply=True)


if __name__ == "__main__":
    unittest.main()
