import json
import os
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from runledger.cache import OriginRecords, inspect_entry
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

    def test_origin_records_are_loaded_once_per_operation_and_refreshed_next_time(self):
        run_id = "a" * 32
        directory = self.root / ".runledger" / "runs" / run_id
        directory.mkdir(parents=True)
        fingerprint = "b" * 64
        task = {"name": "build", "status": "succeeded", "fingerprint": fingerprint,
                "outputs": {"out": "c" * 64}, "output_modes": {"out": 0o644}}
        record = {"id": run_id, "status": "succeeded", "started_at": "2026", "tasks": [task]}
        path = directory / "record.json"
        path.write_text(json.dumps(record))
        entry = {"run_id": run_id, "outputs": task["outputs"], "modes": task["output_modes"]}
        origins = OriginRecords(self.root)
        with patch.object(origins, "_read", wraps=origins._read) as read:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: origins.matches(self.task, fingerprint, entry), range(20)))
            self.assertTrue(all(results))
            read.assert_called_once_with(run_id)
        task["output_modes"]["out"] = 0o600
        path.write_text(json.dumps(record))
        entry["modes"] = {"out": 0o644}
        self.assertFalse(OriginRecords(self.root).matches(self.task, fingerprint, entry))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Requiere tuberías POSIX")
    def test_special_files_are_invalid_without_reading(self):
        os.mkfifo(self.entry)
        self.assertEqual(inspect_entry(self.entry, self.workflow, self.task).reason, "invalid_entry")


if __name__ == "__main__":
    unittest.main()
