from link_support import symlink
import os
import tempfile
import unittest
from pathlib import Path

from runledger.artifacts import ArtifactStore
from runledger.fingerprint import digest_file
from runledger.model import WorkflowError


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "source"
        self.source.write_bytes(b"content")
        self.digest = digest_file(self.source)
        self.store = ArtifactStore(self.root / ".runledger")

    def test_round_trip_and_deduplication(self):
        self.store.put(self.source, self.digest)
        self.store.put(self.source, self.digest)
        self.assertTrue(self.store.contains(self.digest))
        destination = self.root / "build" / "output"
        self.store.restore(self.digest, destination, 0o755)
        self.assertEqual(destination.read_bytes(), b"content")
        if os.name != "nt":
            self.assertEqual(destination.stat().st_mode & 0o777, 0o755)
        self.assertEqual(len([p for p in self.store.root.rglob("*") if p.is_file()]), 1)

    def test_corruption_never_replaces_destination(self):
        self.store.put(self.source, self.digest)
        self.store._path(self.digest).write_bytes(b"corrupt")
        destination = self.root / "existing"
        destination.write_bytes(b"keep")
        self.assertFalse(self.store.contains(self.digest))
        with self.assertRaisesRegex(WorkflowError, "dañado"):
            self.store.restore(self.digest, destination)
        self.assertEqual(destination.read_bytes(), b"keep")
        self.store.put(self.source, self.digest)
        self.assertTrue(self.store.contains(self.digest))

    def test_rejects_bad_digests_and_changed_sources(self):
        with self.assertRaises(WorkflowError):
            self.store.contains("../outside")
        self.source.write_bytes(b"changed")
        with self.assertRaisesRegex(WorkflowError, "cambió"):
            self.store.put(self.source, self.digest)
        self.assertFalse(self.store.contains(self.digest))

    def test_rejects_symlinked_store(self):
        outside = self.root / "outside"
        outside.mkdir()
        self.store.root.parent.mkdir()
        symlink(self.store.root, outside, target_is_directory=True)
        with self.assertRaisesRegex(WorkflowError, "enlace"):
            self.store.put(self.source, self.digest)


if __name__ == "__main__":
    unittest.main()
