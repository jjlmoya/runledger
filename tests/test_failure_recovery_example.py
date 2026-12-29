import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.audit import audit_state
from runledger.diagnose import diagnose_record
from runledger.engine import run_workflow
from runledger.model import load_workflow


class FailureRecoveryExampleTests(unittest.TestCase):
    def test_fixing_the_rule_resumes_the_verified_collection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "project"
            example = Path(__file__).resolve().parents[1] / "examples" / "failure-recovery"
            shutil.copytree(example, root, ignore=shutil.ignore_patterns("build", ".runledger", "__pycache__"))
            manifest = root / "workflow.json"
            config = json.loads(manifest.read_text(encoding="utf-8"))
            for task in config["tasks"].values():
                task["argv"][0] = sys.executable
            manifest.write_text(json.dumps(config), encoding="utf-8")
            workflow = load_workflow(manifest)
            failed = run_workflow(workflow, keep_going=True)
            self.assertEqual([task["status"] for task in failed["tasks"]], ["succeeded", "failed", "skipped"])
            self.assertEqual(diagnose_record(failed)["issues"][-1]["causes"], ["validate"])
            self.assertFalse((root / "build/report.md").exists())
            (root / "rules.json").write_text('{"maximum_units": 20}\n', encoding="utf-8")
            resumed = run_workflow(workflow, resume=failed["id"])
            self.assertEqual([task["status"] for task in resumed["tasks"]], ["resumed", "succeeded", "succeeded"])
            self.assertIn("| NOTEBOOK | 6 |", (root / "build/report.md").read_text(encoding="utf-8"))
            self.assertEqual(audit_state(root)["status"], "ok")


if __name__ == "__main__":
    unittest.main()
