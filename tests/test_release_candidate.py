import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import release_candidate as candidate


class ReleaseCandidateTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.commit = "a" * 40
        self.wheel = self.root / "runledger-0.1.0-py3-none-any.whl"
        self.source = self.root / "runledger-0.1.0.tar.gz"
        with zipfile.ZipFile(self.wheel, "w") as wheel:
            wheel.writestr("runledger-0.1.0.dist-info/METADATA",
                           "Name: runledger\nVersion: 0.1.0\n")
        self.source.write_bytes(b"source fixture")
        self.check = patch.object(candidate, "check_distributions")
        self.check_distributions = self.check.start()
        self.addCleanup(self.check.stop)

    def test_create_and_verify_bind_files_to_commit(self):
        candidate.create(self.root, self.commit)
        candidate.verify(self.root, self.commit)
        data = json.loads((self.root / "candidate.json").read_text())
        self.assertEqual(data["commit"], self.commit)
        self.assertEqual(data["version"], "0.1.0")
        self.assertEqual(len(data["files"]), 2)
        sums = (self.root / "SHA256SUMS").read_text()
        for path in (self.wheel, self.source, self.root / "candidate.json"):
            self.assertIn(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n", sums)
        with self.assertRaisesRegex(ValueError, "commit"):
            candidate.verify(self.root, "b" * 40)
        with self.assertRaises(ValueError):
            candidate.create(self.root, self.commit)

    def test_rejects_modified_artifact_manifest_and_checksums(self):
        candidate.create(self.root, self.commit)
        original = self.source.read_bytes()
        self.source.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "manifest"):
            candidate.verify(self.root)
        self.source.write_bytes(original)
        sums = self.root / "SHA256SUMS"
        original_sums = sums.read_text()
        sums.write_text(original_sums.replace(self.source.name, "wrong.tar.gz"))
        with self.assertRaisesRegex(ValueError, "checksums"):
            candidate.verify(self.root)
        sums.write_text(original_sums)
        manifest = self.root / "candidate.json"
        data = json.loads(manifest.read_text())
        data["version"] = "9.0.0"
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "manifest"):
            candidate.verify(self.root)

    def test_rejects_extra_files_invalid_commit_and_mismatched_names(self):
        with self.assertRaisesRegex(ValueError, "commit"):
            candidate.create(self.root, "abc")
        extra = self.root / "unexpected.txt"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "exactly one"):
            candidate.create(self.root, self.commit)
        extra.unlink()
        self.source.rename(self.root / "runledger-0.2.0.tar.gz")
        with self.assertRaisesRegex(ValueError, "disagree"):
            candidate.create(self.root, self.commit)

    def test_failed_distribution_check_leaves_no_seal(self):
        self.check_distributions.side_effect = ValueError("invalid distribution")
        with self.assertRaisesRegex(ValueError, "invalid distribution"):
            candidate.create(self.root, self.commit)
        self.assertFalse((self.root / "candidate.json").exists())
        self.assertFalse((self.root / "SHA256SUMS").exists())


if __name__ == "__main__":
    unittest.main()
