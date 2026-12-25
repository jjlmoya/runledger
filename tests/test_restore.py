from link_support import symlink
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.artifacts import ArtifactStore, restore_outputs
from runledger.engine import run_workflow
from runledger.fingerprint import digest_file
from runledger.model import WorkflowError, load_workflow
from runledger.verify import verify_run


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c",
                               "from pathlib import Path; p=Path('out'); p.write_text('original'); p.chmod(0o755)"],
                      "outputs": ["out"], "cache": True}
        }}))
        self.workflow = load_workflow(manifest)
        self.out = self.root / "out"

    def test_explicit_restore_recovers_missing_and_changed_outputs(self):
        first = run_workflow(self.workflow)
        self.out.unlink()
        restored = run_workflow(self.workflow, restore=True)
        self.assertEqual(restored["tasks"][0]["status"], "restored")
        self.assertEqual(restored["tasks"][0]["cached_from"], first["id"])
        self.assertEqual(self.out.read_text(), "original")
        if os.name != "nt":
            self.assertEqual(self.out.stat().st_mode & 0o777, 0o755)
        self.assertEqual(verify_run(restored["id"], self.root)["status"], "verified")
        self.out.write_text("changed")
        self.assertEqual(run_workflow(self.workflow, restore=True)["tasks"][0]["status"], "restored")
        self.assertEqual(self.out.read_text(), "original")

    def test_default_reruns_and_corrupt_objects_fall_back_to_execution(self):
        first = run_workflow(self.workflow)
        digest = first["tasks"][0]["outputs"]["out"]
        self.out.unlink()
        self.assertEqual(run_workflow(self.workflow)["tasks"][0]["status"], "succeeded")
        store = ArtifactStore(self.root / ".runledger")
        store._path(digest).write_text("corrupt")
        self.out.unlink()
        result = run_workflow(self.workflow, restore=True)["tasks"][0]
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["cache"]["reason"], "artifact_unavailable")
        self.assertTrue(store.contains(digest))

    def test_refuses_to_restore_through_symlinks(self):
        run_workflow(self.workflow)
        self.out.unlink()
        protected = self.root / "protected"
        protected.write_text("keep")
        symlink(self.out, protected)
        result = run_workflow(self.workflow, restore=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("enlaces", result["tasks"][0]["error"])
        self.assertEqual(protected.read_text(), "keep")

    def test_restore_and_no_cache_conflict(self):
        with self.assertRaises(WorkflowError):
            run_workflow(self.workflow, use_cache=False, restore=True)

    def test_staging_failure_leaves_all_existing_outputs_untouched(self):
        store = ArtifactStore(self.root / ".runledger")
        outputs, modes = {}, {}
        for name in ("one", "two"):
            source = self.root / (name + ".source")
            source.write_text("saved " + name, encoding="utf-8")
            outputs[name] = digest_file(source)
            modes[name] = 0o644
            store.put(source, outputs[name])
            (self.root / name).write_text("current " + name, encoding="utf-8")
        restore = store.restore
        def fail_second(digest, destination, mode):
            if digest == outputs["two"]:
                raise OSError("staging failed")
            restore(digest, destination, mode)
        with patch.object(store, "restore", side_effect=fail_second), self.assertRaises(OSError):
            restore_outputs(store, self.workflow, outputs, modes)
        for name in outputs:
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), "current " + name)
        self.assertEqual(list(self.root.glob(".runledger-restore-*")), [])
        self.assertTrue(restore_outputs(store, self.workflow, outputs, modes))
        for name in outputs:
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), "saved " + name)

    def test_replacement_failure_rolls_back_existing_and_new_outputs(self):
        store = ArtifactStore(self.root / ".runledger")
        outputs, modes = {}, {}
        for name in ("new", "one", "two"):
            source = self.root / (name + ".source")
            source.write_text("saved " + name, encoding="utf-8")
            outputs[name], modes[name] = digest_file(source), 0o644
            store.put(source, outputs[name])
        for name in ("one", "two"):
            (self.root / name).write_text("current " + name, encoding="utf-8")
        replace = os.replace
        def fail_publish(source, destination):
            if Path(source).name.startswith(".runledger-restore-") and Path(destination).name == "two":
                raise OSError("replacement failed")
            return replace(source, destination)
        with patch("runledger.artifacts.os.replace", side_effect=fail_publish), self.assertRaises(OSError):
            restore_outputs(store, self.workflow, outputs, modes)
        self.assertFalse((self.root / "new").exists())
        for name in ("one", "two"):
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), "current " + name)
        self.assertEqual(list(self.root.glob(".runledger-*-*")), [])

    def test_failed_rollback_preserves_backup_for_recovery(self):
        store = ArtifactStore(self.root / ".runledger")
        outputs, modes = {}, {}
        for name in ("one", "two"):
            source = self.root / (name + ".source")
            source.write_text("saved " + name, encoding="utf-8")
            outputs[name], modes[name] = digest_file(source), 0o644
            store.put(source, outputs[name])
            (self.root / name).write_text("current " + name, encoding="utf-8")
        replace = os.replace
        def fail_publish_and_rollback(source, destination):
            source, destination = Path(source), Path(destination)
            if ((source.name.startswith(".runledger-restore-") and destination.name == "two")
                    or (source.name.startswith(".runledger-backup-") and destination.name == "one")):
                raise OSError("replacement failed")
            return replace(source, destination)
        with patch("runledger.artifacts.os.replace", side_effect=fail_publish_and_rollback):
            with self.assertRaisesRegex(WorkflowError, "No se pudo revertir"):
                restore_outputs(store, self.workflow, outputs, modes)
        backups = list(self.root.glob(".runledger-backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "current one")
        self.assertEqual((self.root / "two").read_text(encoding="utf-8"), "current two")


if __name__ == "__main__":
    unittest.main()
