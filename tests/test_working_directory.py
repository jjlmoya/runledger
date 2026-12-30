import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from link_support import symlink
from runledger.doctor import inspect_prerequisites
from runledger.diagnose import diagnose_record, render_diagnosis
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow
from runledger.portable_outcomes import project_outcomes, validate_outcomes
from runledger.reproducibility import check_reproducibility
from runledger.run_summary import render_run_summary
from runledger.workflow_diff import compare_workflows


class WorkingDirectoryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.manifest = self.root / "workflow.json"
        for directory in ("api", "web"):
            (self.root / directory).mkdir()

    def workflow(self, cwd, **fields):
        task = {"argv": [sys.executable, "-c", "from pathlib import Path; Path('../out').write_text(Path.cwd().name)"],
                "cwd": cwd, "outputs": ["out"], "cache": True, **fields}
        self.manifest.write_text(json.dumps({"tasks": {"build": task}}), encoding="utf-8")
        return load_workflow(self.manifest)

    def test_execution_cache_and_reproducibility_follow_cwd(self):
        first = self.workflow("api")
        self.assertEqual(inspect_prerequisites(first)["status"], "ready")
        record = run_workflow(first)
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "api")
        self.assertEqual(record["tasks"][0]["provenance"]["cwd"], "api")
        self.assertEqual(run_workflow(first)["tasks"][0]["status"], "cached")
        second = self.workflow("web")
        self.assertEqual(compare_workflows(first, second)["tasks"][0]["fields"], ["cwd"])
        check = check_reproducibility(record, second)
        self.assertEqual(check["status"], "changed")
        self.assertIn("cwd", check["tasks"][0]["fields"])
        self.assertEqual(run_workflow(second)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "web")

    def test_missing_and_non_directory_are_reported_without_execution(self):
        (self.root / "file").write_text("x")
        for cwd, code in (("missing", "working_directory_missing"), ("file", "working_directory_not_directory")):
            with self.subTest(cwd=cwd):
                workflow = self.workflow(cwd)
                self.assertIn(code, {issue["code"] for issue in inspect_prerequisites(workflow)["issues"]})
                preview = preview_workflow(workflow)[0]
                self.assertEqual(preview["status"], "blocked")
                self.assertEqual(preview["reason"], code)
                self.assertEqual(preview["path"], cwd)
                cli = subprocess.run([sys.executable, "-m", "runledger", "preview", str(self.manifest)],
                                     capture_output=True, text=True, check=False)
                self.assertEqual(cli.returncode, 1)
                self.assertIn(f"{code}) · {cwd}", cli.stdout)
                record = run_workflow(workflow)
                self.assertEqual(record["status"], "failed")
                status = "missing" if cwd == "missing" else "not_directory"
                task = record["tasks"][0]
                self.assertEqual(task["failure_kind"], "unavailable_working_directory")
                self.assertEqual(task["failure_details"], {"directory_status": status, "directory": cwd})
                diagnosis = diagnose_record(record)
                self.assertEqual(diagnosis["issues"][0]["details"], task["failure_details"])
                self.assertIn(cwd, render_run_summary(record))
                self.assertNotIn(cwd, render_diagnosis(diagnosis, language="en"))
                outcomes = project_outcomes(record)
                validate_outcomes(outcomes, record["tasks"], record["planned_tasks"], record["task_dependencies"])
                self.assertEqual(outcomes["build"]["failure_kind"], "unavailable_working_directory")
                self.assertNotIn("directory", outcomes["build"])
                self.assertFalse((self.root / "out").exists())

    def test_unavailable_directory_blocks_dependents(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable], "cwd": "missing"},
            "report": {"argv": [sys.executable], "depends_on": ["build"]},
        }}), encoding="utf-8")
        build, report = preview_workflow(load_workflow(self.manifest), ["report"])
        self.assertEqual(build["reason"], "working_directory_missing")
        self.assertEqual(report["reason"], "dependency_blocked")
        self.assertEqual(report["dependencies"], ["build"])

    def test_rejects_unsafe_paths_and_normalizes_root(self):
        for cwd in ("../outside", "/absolute", ".runledger", "api/../web", "api\\web", "", 4):
            with self.subTest(cwd=cwd), self.assertRaises(WorkflowError):
                self.workflow(cwd)
        root = self.workflow(".")
        self.assertIsNone(root.tasks["build"].cwd)
        with tempfile.TemporaryDirectory() as external:
            symlink(self.root / "outside", external, target_is_directory=True)
            with self.assertRaises(WorkflowError):
                self.workflow("outside")

    def test_symlink_target_changes_invalidate_fingerprint(self):
        link = self.root / "current"
        symlink(link, self.root / "api", target_is_directory=True)
        workflow = self.workflow("current")
        record = run_workflow(workflow)
        link.unlink()
        symlink(link, self.root / "web", target_is_directory=True)
        check = check_reproducibility(record, workflow)
        self.assertEqual(check["status"], "changed")
        self.assertIn("resolved_cwd", check["tasks"][0]["fields"])

    @unittest.skipIf(os.name == "nt", "POSIX executable symlinks")
    def test_relative_executable_is_resolved_from_task_directory(self):
        symlink(self.root / "api" / "python", sys.executable)
        workflow = self.workflow("api", argv=["./python", "-c", "from pathlib import Path; Path('../out').write_text('ok')"])
        self.assertEqual(inspect_prerequisites(workflow)["status"], "ready")
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")
        self.assertEqual((self.root / "out").read_text(), "ok")


if __name__ == "__main__":
    unittest.main()
