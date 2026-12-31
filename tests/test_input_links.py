import json
from pathlib import Path
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.preview import preview_workflow
from runledger.verify import verify_run


class InputLinkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def link(self, path, target, *, directory=False):
        try:
            path.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")

    def workflow(self, code, **options):
        task = {"argv": [sys.executable, "-c", code], "outputs": ["out"], "cache": True, **options}
        path = self.root / "workflow.json"
        path.write_text(json.dumps({"tasks": {"build": task}}), encoding="utf-8")
        return load_workflow(path)

    def test_retargeted_file_with_identical_bytes_invalidates_cache_and_verification(self):
        for name in ("a", "b"):
            (self.root / name).write_text("same", encoding="utf-8")
        link = self.root / "current"
        self.link(link, "a")
        workflow = self.workflow("import os; from pathlib import Path; Path('out').write_text(os.readlink('current'))",
                                 inputs=["current"])
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        self.assertEqual(len(first["tasks"][0]["provenance"]["input_links"]["current"]), 64)
        link.unlink()
        self.link(link, "b")
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(verify_run(first["id"], self.root, workflow_file=self.root / "workflow.json")["status"], "changed")
        self.assertEqual(preview_workflow(workflow)[0]["status"], "execute")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(encoding="utf-8"), "b")

    def test_directory_link_and_link_removal_are_tracked(self):
        for name in ("a", "b"):
            (self.root / name).mkdir()
            (self.root / name / "file").write_text("same", encoding="utf-8")
        link = self.root / "alias"
        self.link(link, "a", directory=True)
        workflow = self.workflow("from pathlib import Path; Path('out').write_text(str(Path('alias/file').resolve()))",
                                 inputs=["alias/file"])
        first = run_workflow(workflow)
        link.unlink()
        self.link(link, "b", directory=True)
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        second = run_workflow(workflow)
        self.assertEqual(second["tasks"][0]["status"], "succeeded")
        link.unlink()
        link.mkdir()
        (link / "file").write_text("same", encoding="utf-8")
        self.assertEqual(verify_run(second["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")

    def test_link_change_during_task_prevents_cache_record(self):
        for name in ("a", "b"):
            (self.root / name).write_text("same", encoding="utf-8")
        self.link(self.root / "current", "a")
        code = ("import os; from pathlib import Path; os.unlink('current'); os.symlink('b', 'current'); "
                "Path('out').write_text('done')")
        result = run_workflow(self.workflow(code, inputs=["current"]))
        self.assertEqual(result["status"], "failed")
        self.assertIn("input_links", result["tasks"][0]["snapshot_changes"])
        self.assertIn("current", result["tasks"][0]["snapshot_paths"])
        self.assertFalse(list((self.root / ".runledger/cache").glob("*.json")))

    def test_globbed_link_retarget_invalidates_even_with_identical_bytes(self):
        (self.root / "data").mkdir()
        for name in ("a", "b"):
            (self.root / "data" / name).write_text("same", encoding="utf-8")
        link = self.root / "data/current.csv"
        self.link(link, "a")
        workflow = self.workflow("import os; from pathlib import Path; Path('out').write_text(os.readlink('data/current.csv'))",
                                 input_globs=["data/*.csv"])
        first = run_workflow(workflow)
        link.unlink()
        self.link(link, "b")
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(encoding="utf-8"), "b")

    def test_legacy_record_without_link_provenance_cannot_fully_verify_inputs(self):
        (self.root / "input").write_text("same", encoding="utf-8")
        workflow = self.workflow("from pathlib import Path; Path('out').write_text('ok')", inputs=["input"])
        run = run_workflow(workflow)
        record = self.root / ".runledger/runs" / run["id"] / "record.json"
        data = json.loads(record.read_text(encoding="utf-8"))
        del data["tasks"][0]["provenance"]["input_links"]
        record.write_text(json.dumps(data), encoding="utf-8")
        result = verify_run(run["id"], self.root, inputs=True)
        self.assertEqual(result["status"], "unverifiable")
        self.assertEqual(result["unavailable_inputs"], ["build"])


if __name__ == "__main__":
    unittest.main()
