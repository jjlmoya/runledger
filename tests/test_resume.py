import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow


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


if __name__ == "__main__":
    unittest.main()
