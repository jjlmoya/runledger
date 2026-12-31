import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow
from runledger.retention import prune_runs
from runledger.resume import load_candidates
from runledger.storage import write_json


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"], "outputs": ["out"]},
            "finish": {"argv": [sys.executable, "-c", "from pathlib import Path; assert Path('allow').exists()"],
                       "depends_on": ["build"]},
        }}))
        self.workflow = load_workflow(manifest)

    @unittest.skipIf(os.name == "nt", "Permisos POSIX")
    def test_resume_rechecks_output_permissions(self):
        failed = run_workflow(self.workflow)
        (self.root / "allow").touch()
        output = self.root / "out"
        output.chmod((output.stat().st_mode & 0o777) ^ 0o100)
        result = run_workflow(self.workflow, resume=failed["id"])
        self.assertEqual(result["tasks"][0]["status"], "succeeded")

    def test_resume_reuses_only_matching_outputs(self):
        failed = run_workflow(self.workflow)
        self.assertEqual(failed["status"], "failed")
        (self.root / "allow").touch()
        resumed = run_workflow(self.workflow, resume=failed["id"], jobs=2)
        self.assertEqual(resumed["status"], "succeeded")
        self.assertEqual(resumed["tasks"][0]["status"], "resumed")
        (self.root / "out").write_text("changed")
        rerun = run_workflow(self.workflow, resume=failed["id"])
        self.assertEqual(rerun["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "ok")
        with self.assertRaises(WorkflowError):
            run_workflow(self.workflow, resume=resumed["id"])
        with self.assertRaises(WorkflowError):
            run_workflow(self.workflow, resume=failed["id"], use_cache=False)

    def test_resume_without_targets_preserves_original_selection_in_cli_and_api(self):
        manifest = self.root / "workflow.json"
        config = json.loads(manifest.read_text())
        config["tasks"]["unrelated"] = {"argv": [sys.executable, "-c", "open('unexpected', 'w').close()"]}
        manifest.write_text(json.dumps(config))
        workflow = load_workflow(manifest)
        failed = run_workflow(workflow, ["finish"])
        (self.root / "allow").touch()
        preview = preview_workflow(workflow, resume=failed["id"])
        self.assertEqual([task["name"] for task in preview], ["build", "finish"])
        command = [sys.executable, "-m", "runledger"]
        for action in ("preview", "run"):
            result = subprocess.run([*command, action, str(manifest), "--resume", failed["id"], "--json"],
                                    capture_output=True, text=True, check=True, timeout=15)
            data = json.loads(result.stdout)
            tasks = data if action == "preview" else data["tasks"]
            self.assertEqual([task["name"] for task in tasks], ["build", "finish"])
        self.assertFalse((self.root / "unexpected").exists())
        explicit = run_workflow(workflow, ["unrelated"], resume=failed["id"])
        self.assertEqual([task["name"] for task in explicit["tasks"]], ["unrelated"])
        self.assertTrue((self.root / "unexpected").exists())

    def test_resume_all_uses_recorded_plan_and_rejects_missing_targets(self):
        failed = run_workflow(self.workflow)
        manifest = self.root / "workflow.json"
        config = json.loads(manifest.read_text())
        config["tasks"]["new"] = {"argv": [sys.executable, "-c", "open('unexpected', 'w').close()"]}
        manifest.write_text(json.dumps(config))
        (self.root / "allow").touch()
        updated = load_workflow(manifest)
        resumed = run_workflow(updated, resume=failed["id"])
        self.assertEqual([task["name"] for task in resumed["tasks"]], ["build", "finish"])
        self.assertFalse((self.root / "unexpected").exists())
        del config["tasks"]["finish"]
        manifest.write_text(json.dumps(config))
        with self.assertRaisesRegex(WorkflowError, "ya no están disponibles"):
            preview_workflow(load_workflow(manifest), resume=failed["id"])

    def test_preview_resume_matches_execution_without_writing(self):
        failed = run_workflow(self.workflow)
        storage = self.root / ".runledger"
        before = {path.relative_to(storage): path.read_bytes() for path in storage.rglob("*") if path.is_file()}
        preview = preview_workflow(self.workflow, resume=failed["id"], restore=True)
        self.assertEqual([task["status"] for task in preview], ["resumed", "execute"])
        self.assertEqual(preview[0]["resumed_from"], failed["id"])
        after = {path.relative_to(storage): path.read_bytes() for path in storage.rglob("*") if path.is_file()}
        self.assertEqual(before, after)
        cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.root / "workflow.json"),
                              "--resume", failed["id"], "--json"], check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(cli.stdout)[0]["status"], "resumed")
        (self.root / "out").write_text("changed")
        preview = preview_workflow(self.workflow, resume=failed["id"])
        self.assertEqual([task["status"] for task in preview], ["execute", "deferred"])

    def test_duplicate_task_names_cannot_be_resumed(self):
        failed = run_workflow(self.workflow)
        failed["tasks"].append(dict(failed["tasks"][0]))
        path = self.root / ".runledger" / "runs" / failed["id"] / "record.json"
        write_json(path, failed)
        with self.assertRaisesRegex(WorkflowError, "duplicados"):
            preview_workflow(self.workflow, resume=failed["id"])
        with self.assertRaisesRegex(WorkflowError, "duplicados"):
            run_workflow(self.workflow, resume=failed["id"])

    def test_resume_rejects_broken_and_cyclic_reuse_origins(self):
        first = run_workflow(self.workflow)
        second = run_workflow(self.workflow, resume=first["id"])
        third = run_workflow(self.workflow, resume=second["id"])
        self.assertEqual(preview_workflow(self.workflow, resume=third["id"])[0]["status"], "resumed")
        path = self.root / ".runledger" / "runs" / second["id"] / "record.json"
        for source in ("invalid", "0" * 32, second["id"]):
            with self.subTest(source=source):
                second["tasks"][0]["resumed_from"] = source
                write_json(path, second)
                for operation in (preview_workflow, run_workflow):
                    with self.assertRaises(WorkflowError):
                        operation(self.workflow, resume=third["id"])
        second["tasks"][0]["resumed_from"] = first["id"]
        write_json(path, second)
        self.assertEqual(preview_workflow(self.workflow, resume=third["id"])[0]["status"], "resumed")

    def test_resume_rejects_another_workflow_even_with_explicit_targets(self):
        failed = run_workflow(self.workflow)
        other = self.root / "other.json"
        other.write_bytes((self.root / "workflow.json").read_bytes())
        workflow = load_workflow(other)
        storage = self.root / ".runledger" / "runs"
        before = set(storage.iterdir())
        for operation in (preview_workflow, run_workflow):
            for targets in (None, ["finish"]):
                with self.subTest(operation=operation.__name__, targets=targets):
                    with self.assertRaisesRegex(WorkflowError, "otro flujo"):
                        operation(workflow, targets, resume=failed["id"])
        self.assertEqual(before, set(storage.iterdir()))
        self.assertEqual(preview_workflow(self.workflow, ["finish"], resume=failed["id"])[0]["status"], "resumed")

    def test_resume_holds_lock_while_selecting_source(self):
        source = run_workflow(self.workflow)
        run_workflow(self.workflow)
        (self.root / "allow").touch()

        def select(identifier, workflow):
            with self.assertRaisesRegex(WorkflowError, "otra ejecución"):
                prune_runs(workflow.root, keep=1, apply=True)
            return load_candidates(identifier, workflow)

        with patch("runledger.engine.load_candidates", side_effect=select):
            result = run_workflow(self.workflow, resume=source["id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["tasks"][0]["resumed_from"], source["id"])
        self.assertTrue((self.root / ".runledger" / "runs" / source["id"]).is_dir())
        self.assertFalse((self.root / ".runledger" / "lock").exists())


if __name__ == "__main__":
    unittest.main()
