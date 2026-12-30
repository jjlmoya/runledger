import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.graph import render_dot, render_mermaid
from runledger.model import WorkflowError, load_workflow


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "flow.json"
        command = [sys.executable, "-c", "raise RuntimeError('secret-command')"]
        self.manifest.write_text(json.dumps({"tasks": {
            "fetch": {"argv": command, "resources": ["network"], "env": {"TOKEN": "secret-value"}},
            "build": {"argv": command, "depends_on": ["fetch"]},
            "other": {"argv": command},
        }}), encoding="utf-8")
        self.workflow = load_workflow(self.manifest)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "runledger", "plan", str(self.manifest), *args],
                              capture_output=True)

    def test_selected_graph_contains_dependencies_and_resources_only(self):
        graph = render_dot(self.workflow, ["build"])
        self.assertEqual(graph, 'digraph runledger {\n  rankdir=LR;\n'
                         '  "fetch" [label="fetch\\nResources: network"];\n'
                         '  "build" [label="build"];\n  "fetch" -> "build";\n}\n')
        self.assertNotIn("other", graph)
        self.assertNotIn("secret", graph)
        self.assertIn('"other" [label="other"]', render_dot(self.workflow))
        self.assertFalse((self.root / ".runledger").exists())

    def test_cli_and_invalid_combinations(self):
        result = self.cli("build", "--dot")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode("utf-8"), render_dot(self.workflow, ["build"]))
        for args in (("--dot", "--json"), ("--dot", "--schedule"), ("--dot", "--jobs", "2"),
                     ("missing", "--dot")):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
        with self.assertRaises(WorkflowError):
            render_dot(self.workflow, ["missing"])
        self.assertFalse((self.root / ".runledger").exists())

    def test_mermaid_exports_selected_graph_without_commands(self):
        graph = render_mermaid(self.workflow, ["build"])
        self.assertEqual(graph, 'flowchart LR\n  n0["fetch<br/>Resources: network"]\n'
                         '  n1["build"]\n  n0 --> n1\n')
        self.assertNotIn("secret", graph)
        self.assertNotIn("other", graph)
        result = self.cli("build", "--mermaid")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode("utf-8"), graph)
        for args in (("--mermaid", "--dot"), ("--mermaid", "--json"), ("--mermaid", "--schedule"),
                     ("--mermaid", "--jobs", "2"), ("missing", "--mermaid")):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
        self.assertFalse((self.root / ".runledger").exists())

    def test_mermaid_uses_safe_ids_for_keyword_task_names(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "end": {"argv": ["x"]}, "subgraph": {"argv": ["x"], "depends_on": ["end"]},
        }}))
        graph = render_mermaid(load_workflow(self.manifest))
        self.assertEqual(graph, 'flowchart LR\n  n0["end"]\n  n1["subgraph"]\n  n0 --> n1\n')


if __name__ == "__main__":
    unittest.main()
