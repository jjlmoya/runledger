import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.fingerprint import digest_file, digest_json, task_environment, task_snapshot
from runledger.model import WorkflowError, load_workflow
from runledger.storage import show_run


class ProvenanceTests(unittest.TestCase):
    def test_records_the_loaded_manifest_and_inputs_without_environment_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "source").write_text("input", encoding="utf-8")
            manifest = root / "flow.json"
            manifest.write_bytes(json.dumps({"tasks": {
                "task": {"argv": [sys.executable, "-c", "pass"], "inputs": ["source"],
                         "env": {"TOKEN": "private-value"}}
            }}).encode("utf-8"))
            manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()
            workflow = load_workflow(manifest)
            task = workflow.tasks["task"]
            snapshot = task_snapshot(workflow, task, {}, task_environment(task))
            result = run_workflow(workflow)
            record = show_run(result["id"], root)
            self.assertEqual(record["workflow"], {"file": "flow.json", "sha256": manifest_hash})
            entry = record["tasks"][0]
            self.assertEqual(entry["fingerprint"], digest_json(snapshot))
            self.assertEqual(entry["provenance"]["inputs"]["source"], digest_file(root / "source"))
            self.assertEqual(entry["provenance"]["argv"], list(task.argv))
            self.assertIn("TOKEN", entry["provenance"]["environment_keys"])
            self.assertNotIn("private-value", json.dumps(record))
            manifest.write_text("changed after loading", encoding="utf-8")
            with self.assertRaisesRegex(WorkflowError, "flujo cambió"):
                run_workflow(workflow)


if __name__ == "__main__":
    unittest.main()
