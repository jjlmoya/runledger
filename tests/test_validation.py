import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_unpaired_unicode_is_rejected_before_execution(self):
        for task in (
            {"argv": [sys.executable, "-c", "pass", "\ud800"]},
            {"argv": [sys.executable], "env": {"TOKEN": "\udfff"}},
            {"argv": [sys.executable], "env": {"\ud800": "value"}},
        ):
            with self.subTest(task=ascii(task)):
                self.assertFalse(self.validate({"a": task})["valid"])
                diagnostic = validate_workflow(self.manifest, language="en")["diagnostics"][0]
                self.assertEqual(diagnostic["code"], "invalid_unicode")
                self.assertIn("unpaired Unicode surrogate", diagnostic["message"])
                cli = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest), "--json"],
                                     capture_output=True)
                self.assertEqual(cli.returncode, 2)
                self.assertNotIn(b"Traceback", cli.stderr)
                self.assertFalse((self.root / ".runledger").exists())

    def test_unicode_scalar_pairs_and_literal_characters_are_accepted(self):
        self.assertTrue(self.validate({"a": {"argv": [sys.executable, "😀", "café"],
                                            "env": {"LABEL": "🚀"}}})["valid"])
        self.manifest.write_text('{"tasks":{"a":{"argv":["x","\\ud83d\\ude00"]}}}', encoding="utf-8")
        self.assertTrue(validate_workflow(self.manifest)["valid"])

    def test_optional_schema_reference_is_metadata_only(self):
        tasks = {"build": {"argv": [sys.executable, "-c", "pass"]}}
        self.manifest.write_text(json.dumps({"$schema": "./missing-schema.json", "tasks": tasks}), encoding="utf-8")
        self.assertEqual(validate_workflow(self.manifest), {"valid": True, "diagnostics": [], "order": ["build"]})
        for reference in (None, "", 42, "bad\nreference"):
            with self.subTest(reference=reference):
                self.manifest.write_text(json.dumps({"$schema": reference, "tasks": tasks}), encoding="utf-8")
                diagnostic = validate_workflow(self.manifest)["diagnostics"][0]
                self.assertEqual(diagnostic["code"], "invalid_schema_reference")
                self.assertEqual(diagnostic["location"], "/$schema")

    def test_json_syntax_and_read_errors(self):
        self.assertEqual(validate_workflow(self.manifest)["diagnostics"][0]["code"], "read_error")
        self.manifest.write_text('{\n  "tasks": }')
        diagnostic = validate_workflow(self.manifest)["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "invalid_json")
        self.assertEqual(diagnostic["line"], 2)
        self.assertGreater(diagnostic["column"], 0)

    def test_excessive_json_nesting_and_integer_size_do_not_crash(self):
        cases = ("[" * 2000 + "0" + "]" * 2000,
                 '{"tasks":{"a":{"argv":["echo"],"timeout":' + "9" * 5000 + "}}}")
        for content in cases:
            with self.subTest(length=len(content)):
                self.manifest.write_text(content, encoding="utf-8")
                result = validate_workflow(self.manifest)
                self.assertFalse(result["valid"])
                self.assertIn(result["diagnostics"][0]["code"],
                              ("invalid_json", "invalid_structure", "invalid_timeout"))
                cli = subprocess.run([sys.executable, "-m", "runledger", "validate", str(self.manifest), "--json"],
                                     capture_output=True, text=True, timeout=10)
                self.assertEqual(cli.returncode, 2)
                self.assertFalse(json.loads(cli.stdout)["valid"])
                self.assertNotIn("Traceback", cli.stderr)

    def test_decoder_limit_errors_have_a_stable_diagnostic(self):
        self.manifest.write_text('{"tasks":{}}', encoding="utf-8")
        for error in (ValueError("integer limit"), RecursionError("nesting limit")):
            with self.subTest(error=type(error).__name__), patch("runledger.model.json.loads", side_effect=error):
                result = validate_workflow(self.manifest)
                self.assertEqual(result["diagnostics"][0]["code"], "invalid_json")

    def test_duplicate_keys_keep_their_diagnostic(self):
        self.manifest.write_text('{"tasks":{},"tasks":{}}', encoding="utf-8")
        self.assertEqual(validate_workflow(self.manifest)["diagnostics"][0]["code"], "duplicate_key")

    def test_cycle_has_a_stable_code(self):
        result = self.validate({
            "a": {"argv": ["a"], "depends_on": ["b"]},
            "b": {"argv": ["b"], "depends_on": ["a"]},
        })
        self.assertEqual(result["diagnostics"][0]["code"], "dependency_cycle")

    def test_timeout_outside_float_range_is_rejected_before_execution(self):
        result = self.validate({"a": {"argv": [sys.executable, "-c", "pass"], "timeout": 10 ** 400}})
        self.assertFalse(result["valid"])
        self.assertEqual(result["diagnostics"][0]["code"], "invalid_timeout")
        self.assertEqual(result["diagnostics"][0]["location"], "/tasks/a/timeout")
        run = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest)],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 2)
        self.assertNotIn("Traceback", run.stderr)
        self.assertFalse((self.root / ".runledger").exists())
        self.assertTrue(self.validate({"a": {"argv": ["a"], "timeout": 1e100}})["valid"])

    def test_english_diagnostics_preserve_codes_locations_and_details(self):
        cases = [
            ({"a": {"argv": ["a"], "inputs": ["../outside"]}}, "unsafe_path", "Path must be relative"),
            ({"a": {"argv": ["a"], "depends_on": ["missing"]}}, "unknown_task", "Unknown task: missing"),
            ({"a": {"argv": []}}, "empty_list", "at least one entry"),
            ({"a": {"argv": ["a"], "depends_on": ["a"]}}, "dependency_cycle", "a -> a"),
            ({"a": {"argv": ["a"], "retries": 11}}, "invalid_retries", "between 0 and 10"),
        ]
        for tasks, code, message in cases:
            with self.subTest(code=code):
                self.manifest.write_text(json.dumps({"tasks": tasks}))
                spanish = validate_workflow(self.manifest)["diagnostics"][0]
                english = validate_workflow(self.manifest, language="en")["diagnostics"][0]
                self.assertEqual(english["code"], code)
                self.assertEqual(english["location"], spanish["location"])
                self.assertNotEqual(english["message"], spanish["message"])
                self.assertIn(message, english["message"])

    def test_english_syntax_and_missing_file_diagnostics(self):
        self.assertIn("Could not read", validate_workflow(self.manifest, language="en")["diagnostics"][0]["message"])
        self.manifest.write_text('{\n  "tasks": }')
        diagnostic = validate_workflow(self.manifest, language="en")["diagnostics"][0]
        self.assertIn("Invalid JSON", diagnostic["message"])
        self.assertEqual(diagnostic["line"], 2)
        with self.assertRaises(ValueError):
            validate_workflow(self.manifest, language="fr")

    def test_parent_path_diagnostic_is_consistent_on_windows(self):
        self.manifest.write_text(json.dumps({"tasks": {"a": {"argv": ["a"], "inputs": ["../outside"]}}}))
        with patch("runledger.model.sys.platform", "win32"):
            diagnostic = validate_workflow(self.manifest, language="en")["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "unsafe_path")
        self.assertIn("Path must be relative", diagnostic["message"])


if __name__ == "__main__":
    unittest.main()
