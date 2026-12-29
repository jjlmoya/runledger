import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runledger.engine import run_workflow
from runledger.model import load_workflow


class BasicExampleTests(unittest.TestCase):
    def test_unmodified_example_runs_without_python_on_path(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "basic"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "basic"
            shutil.copytree(source, root, ignore=shutil.ignore_patterns("build", ".runledger", "__pycache__"))
            with patch.dict(os.environ, {"PATH": str(root / "no-tools")}):
                workflow = load_workflow(root / "workflow.json")
                self.assertTrue(all(task.argv[0] == sys.executable for task in workflow.tasks.values()))
                first = run_workflow(workflow, ["report"])
                second = run_workflow(workflow, ["report"])
            self.assertEqual([task["status"] for task in first["tasks"]], ["succeeded", "succeeded"])
            self.assertEqual([task["status"] for task in second["tasks"]], ["cached", "cached"])
            self.assertTrue((root / "build/report.md").is_file())
