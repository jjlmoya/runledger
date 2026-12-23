import json
import tempfile
import unittest
from pathlib import Path

from runledger.artifacts import ArtifactStore
from runledger.fingerprint import digest_file
from runledger.maintenance import prune_artifacts
from runledger.model import WorkflowError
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

    def test_preview_and_apply_preserve_history_and_cache_references(self):
        history_digest = self.put("history")
        cache_digest = self.put("cache")
        orphan = self.put("orphan")
        run = self.storage / "runs" / "run"
        run.mkdir(parents=True)
        write_json(run / "record.json", {"tasks": [{"outputs": {"out": history_digest}}]})
        cache = self.storage / "cache"
        cache.mkdir()
        write_json(cache / "entry.json", {"outputs": {"out": cache_digest}})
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
        (cache / "broken.json").write_text("{")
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
