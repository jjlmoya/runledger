import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import load_workflow


class MonorepoExampleTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "monorepo"
        example = Path(__file__).resolve().parents[1] / "examples" / "monorepo"
        shutil.copytree(example, self.root, ignore=shutil.ignore_patterns("build", ".runledger", "__pycache__"))
        manifest = self.root / "workflow.json"
        config = json.loads(manifest.read_text(encoding="utf-8"))
        for task in config["tasks"].values():
            task["argv"][0] = sys.executable
        manifest.write_text(json.dumps(config), encoding="utf-8")
        self.workflow = load_workflow(manifest)

    def statuses(self):
        result = run_workflow(self.workflow, ["deploy"], jobs=2)
        return {task["name"]: task["status"] for task in result["tasks"]}

    def test_components_build_and_invalidate_independently(self):
        self.assertEqual(self.statuses(), {"api": "succeeded", "worker": "succeeded", "deploy": "succeeded"})
        self.assertEqual(self.statuses(), {"api": "cached", "worker": "cached", "deploy": "cached"})
        (self.root / "services/api/component.json").write_text('{"routes":["/health","/users"]}', encoding="utf-8")
        self.assertEqual(self.statuses(), {"api": "succeeded", "worker": "cached", "deploy": "succeeded"})
        deployment = json.loads((self.root / "build/deployment.json").read_text(encoding="utf-8"))
        self.assertEqual(deployment["services"][0]["routes"], ["/health", "/users"])
        self.assertEqual(deployment["services"][1]["queues"], ["notifications", "orders"])

    def test_invalid_component_blocks_deployment(self):
        (self.root / "services/api/component.json").write_text('{"routes":["/health","/health"]}', encoding="utf-8")
        result = run_workflow(self.workflow, ["deploy"], jobs=2, keep_going=True)
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("succeeded", [task["status"] for task in result["tasks"] if task["name"] == "deploy"])
        self.assertFalse((self.root / "build/deployment.json").exists())
