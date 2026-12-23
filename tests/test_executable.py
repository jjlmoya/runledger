import json
import os
import tempfile
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.executable import resolve_executable
from runledger.model import WorkflowError, load_workflow


class ExecutableTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()

    def test_windows_search_uses_declared_path_and_extensions(self):
        executable = self.bin / "tool.EXE"
        executable.write_bytes(b"test")
        env = {"PATH": "missing;bin", "PATHEXT": ".EXE;.CMD"}
        self.assertEqual(resolve_executable(self.root, "tool", env, windows=True), executable)
        self.assertEqual(resolve_executable(self.root, "bin/tool", env, windows=True), executable)
        (self.bin / "batch.CMD").write_text("echo test")
        with self.assertRaisesRegex(WorkflowError, "intérprete"):
            resolve_executable(self.root, "batch", env, windows=True)

    @unittest.skipIf(os.name == "nt", "Script POSIX")
    def test_execution_uses_the_same_path_as_the_fingerprint(self):
        executable = self.bin / "tool"
        executable.write_text("#!/bin/sh\nprintf intended\n")
        executable.chmod(0o755)
        manifest = self.root / "flow.json"
        manifest.write_text(json.dumps({"tasks": {
            "run": {"argv": ["tool"], "env": {"PATH": "bin"}}
        }}))
        result = run_workflow(load_workflow(manifest))
        self.assertEqual(result["status"], "succeeded", result)
        task = result["tasks"][0]
        self.assertIsNotNone(task["provenance"]["executable"]["sha256"])
        output = self.root / ".runledger" / "runs" / result["id"] / "run.stdout"
        self.assertEqual(output.read_text(), "intended")


if __name__ == "__main__":
    unittest.main()
