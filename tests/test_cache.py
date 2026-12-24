import json
import os
import tempfile
import unittest
from pathlib import Path

from runledger.cache import inspect_entry
from runledger.fingerprint import digest_file
from runledger.model import Task, Workflow


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.workflow = Workflow(self.root, {})
        self.task = Task("build", ("build",), (), (), ("out",), {}, True, None)
        self.entry = self.root / "entry.json"
        self.output = self.root / "out"

    def test_missing_and_invalid_entry(self):
        self.assertEqual(inspect_entry(self.entry, self.workflow, self.task).reason, "missing_entry")
        for value in ("not json", "[]", '{"outputs": {}, "run_id": "abc"}'):
            with self.subTest(value=value):
                self.entry.write_text(value)
                self.assertEqual(inspect_entry(self.entry, self.workflow, self.task).reason, "invalid_entry")

    def test_checks_current_outputs(self):
        self.output.write_text("original")
        self.entry.write_text(json.dumps({"run_id": "abc", "outputs": {"out": digest_file(self.output)}}))
        hit = inspect_entry(self.entry, self.workflow, self.task)
        self.assertEqual(hit.reason, "hit")
        self.assertEqual(hit.record["run_id"], "abc")
        self.output.write_text("changed")
        changed = inspect_entry(self.entry, self.workflow, self.task)
        self.assertEqual(changed.summary(), {"reason": "changed_outputs", "paths": ["out"]})
        self.output.unlink()
        self.assertEqual(inspect_entry(self.entry, self.workflow, self.task).reason, "missing_outputs")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Requiere tuberías POSIX")
    def test_special_files_are_invalid_without_reading(self):
        os.mkfifo(self.entry)
        self.assertEqual(inspect_entry(self.entry, self.workflow, self.task).reason, "invalid_entry")


if __name__ == "__main__":
    unittest.main()
