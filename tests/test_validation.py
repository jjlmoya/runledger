import json
import sys
import tempfile
import unittest
from pathlib import Path

from runledger.validation import validate_workflow


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"

    def validate(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}))
        return validate_workflow(self.manifest)

    def test_valid_workflow_never_executes_commands(self):
        result = self.validate({"a": {"argv": [sys.executable, "-c", "open('ran', 'w').close()"]}})
        self.assertEqual(result, {"valid": True, "diagnostics": [], "order": ["a"]})
        self.assertFalse((self.root / "ran").exists())
        self.assertFalse((self.root / ".runledger").exists())

    def test_diagnostics_identify_field_and_error(self):
        result = self.validate({"a": {"argv": ["a"], "inputs": ["../outside"]}})
        self.assertFalse(result["valid"])
        self.assertEqual(result["diagnostics"][0]["code"], "unsafe_path")
        self.assertEqual(result["diagnostics"][0]["location"], "/tasks/a/inputs/0")
        result = self.validate({"a": {"argv": ["a"], "depends_on": ["b"]}})
        self.assertEqual(result["diagnostics"][0]["code"], "unknown_task")
        self.assertEqual(result["diagnostics"][0]["location"], "/tasks/a/depends_on")

    def test_json_syntax_and_read_errors(self):
        self.assertEqual(validate_workflow(self.manifest)["diagnostics"][0]["code"], "read_error")
        self.manifest.write_text('{\n  "tasks": }')
        diagnostic = validate_workflow(self.manifest)["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "invalid_json")
        self.assertEqual(diagnostic["line"], 2)
        self.assertGreater(diagnostic["column"], 0)

    def test_cycle_has_a_stable_code(self):
        result = self.validate({
            "a": {"argv": ["a"], "depends_on": ["b"]},
            "b": {"argv": ["b"], "depends_on": ["a"]},
        })
        self.assertEqual(result["diagnostics"][0]["code"], "dependency_cycle")


if __name__ == "__main__":
    unittest.main()
