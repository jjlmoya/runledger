from link_support import symlink
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.model import WorkflowError
from runledger.storage import _replace_record, history, query_history, run_lock, show_run, storage_path, write_json


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_record_replace_retries_only_transient_windows_errors(self):
        sharing = PermissionError("sharing violation")
        sharing.winerror = 32
        source, destination = self.root / "tmp", self.root / "record.json"
        with patch("runledger.storage.os.replace", side_effect=[sharing, None]) as replace, \
                patch("runledger.storage.time.sleep") as sleep:
            _replace_record(source, destination)
        self.assertEqual(replace.call_count, 2)
        sleep.assert_called_once()
        with patch("runledger.storage.os.replace", side_effect=OSError("disk error")) as replace:
            with self.assertRaisesRegex(OSError, "disk error"):
                _replace_record(source, destination)
        replace.assert_called_once()
        with patch("runledger.storage.os.replace", side_effect=sharing), \
                patch("runledger.storage.time.monotonic", side_effect=[0, 3]):
            with self.assertRaises(PermissionError):
                _replace_record(source, destination)

    def test_lock_is_exclusive_and_released_after_exception(self):
        storage = storage_path(self.root)
        with self.assertRaisesRegex(RuntimeError, "test"):
            with run_lock(storage):
                with self.assertRaisesRegex(WorkflowError, "otra ejecución"):
                    with run_lock(storage):
                        self.fail("lock acquired twice")
                raise RuntimeError("test")
        self.assertFalse((storage / "lock").exists())
        with run_lock(storage):
            self.assertTrue((storage / "lock").exists())

    def test_replaced_lock_is_not_removed_by_previous_owner(self):
        storage = storage_path(self.root)
        lock = storage / "lock"
        old = run_lock(storage, run_id="a" * 32)
        old.__enter__()
        lock.unlink()
        with run_lock(storage, run_id="b" * 32):
            replacement = lock.read_text()
            old.__exit__(None, None, None)
            self.assertEqual(lock.read_text(), replacement)
            with self.assertRaises(WorkflowError):
                with run_lock(storage):
                    self.fail("lock acquired twice")
        self.assertFalse(lock.exists())

    def test_atomic_records_and_unique_prefixes(self):
        runs = storage_path(self.root) / "runs"
        for identifier, date in (("abcd" + "0" * 28, "2026-01-01"), ("abcd" + "1" * 28, "2026-02-01")):
            directory = runs / identifier
            directory.mkdir(parents=True)
            write_json(directory / "record.json", {"id": identifier, "started_at": date, "status": "succeeded", "tasks": []})
        self.assertEqual([r["id"] for r in history(self.root)], ["abcd" + "1" * 28, "abcd" + "0" * 28])
        self.assertEqual(show_run("abcd0", self.root)["id"], "abcd" + "0" * 28)
        with self.assertRaisesRegex(WorkflowError, "ambiguo"):
            show_run("abcd", self.root)
        self.assertFalse(list(runs.glob("*/*.tmp")))

    def test_query_history_filters_before_pagination(self):
        runs = storage_path(self.root) / "runs"
        for index, (status, task) in enumerate((("failed", "build"), ("succeeded", "test"),
                                                 ("failed", "test"), ("failed", "build"))):
            identifier = str(index) * 32
            directory = runs / identifier
            directory.mkdir(parents=True)
            write_json(directory / "record.json", {"id": identifier, "started_at": f"2026-01-0{index + 1}",
                       "status": status, "tasks": [{"name": task, "status": status, "outputs": {}}]})
        result = query_history(self.root, statuses=["failed"], tasks=["build", "test"], limit=1, offset=1)
        self.assertEqual([r["id"] for r in result], ["2" * 32])
        self.assertEqual(len(query_history(self.root, tasks=["build"])), 2)
        self.assertEqual(query_history(self.root, statuses=["succeeded"], tasks=["build"]), [])
        self.assertEqual(query_history(self.root, offset=100), [])
        for options in ({"limit": 0}, {"limit": True}, {"offset": -1}, {"statuses": ["bad"]}, {"tasks": ["../bad"]}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                query_history(self.root, **options)

    def test_history_orders_timestamps_by_instant_across_time_zones(self):
        runs = storage_path(self.root) / "runs"
        dates = ("2026-01-01T10:00:00+02:00", "2026-01-01T09:00:00Z",
                 "2026-01-01T08:30:00", "invalid")
        for index, date in enumerate(dates):
            identifier = str(index) * 32
            directory = runs / identifier
            directory.mkdir(parents=True)
            write_json(directory / "record.json", {"id": identifier, "started_at": date,
                       "status": "succeeded", "tasks": []})
        self.assertEqual([r["id"] for r in history(self.root)], [str(i) * 32 for i in (1, 2, 0, 3)])
        self.assertEqual(query_history(self.root, limit=1, offset=1)[0]["id"], "2" * 32)

    def test_history_skips_malformed_records(self):
        directory = storage_path(self.root) / "runs" / ("a" * 32)
        directory.mkdir(parents=True)
        for record in ({}, [], {"id": "a" * 32, "started_at": 123}):
            write_json(directory / "record.json", record)
            self.assertEqual(history(self.root), [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Requiere tuberías POSIX")
    def test_history_does_not_read_special_files(self):
        directory = storage_path(self.root) / "runs" / ("a" * 32)
        directory.mkdir(parents=True)
        os.mkfifo(directory / "record.json")
        self.assertEqual(history(self.root), [])

    def test_rejects_storage_symlink(self):
        with tempfile.TemporaryDirectory() as external:
            symlink(self.root / ".runledger", external, target_is_directory=True)
            with self.assertRaises(WorkflowError):
                storage_path(self.root)


if __name__ == "__main__":
    unittest.main()
