import json
import subprocess
import sys
import unittest
from importlib.resources import files

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


def schema():
    return json.loads(files("runledger").joinpath("workflow.schema.json").read_text(encoding="utf-8"))


class SchemaTests(unittest.TestCase):
    def test_cli_returns_packaged_schema(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "schema"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), schema())

    @unittest.skipIf(Draft202012Validator is None, "Instala el extra test para validar el esquema")
    def test_schema_and_structural_constraints(self):
        document = schema()
        Draft202012Validator.check_schema(document)
        validator = Draft202012Validator(document)
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["echo", "x", "x"]}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "retries": 2, "retry_delay": 0.5}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "retry_codes": [7, -1]}}}))
        for invalid in (
            {}, {"tasks": {}}, {"tasks": {"a": {"argv": []}}},
            {"tasks": {"a": {"argv": ["x"], "cache": True}}},
            {"tasks": {"a": {"argv": ["x"], "outputs": ["x", "x"]}}},
            {"tasks": {"a": {"argv": ["x"], "env": {"A=B": "x"}}}},
            {"tasks": {"a": {"argv": ["x"], "timeout": 0}}},
            {"tasks": {"a": {"argv": ["x"], "retries": 11}}},
            {"tasks": {"a": {"argv": ["x"], "retry_delay": -1}}},
            {"tasks": {"a": {"argv": ["x"], "retry_delay": 3601}}},
            {"tasks": {"a": {"argv": ["x"], "retry_codes": [0]}}},
            {"tasks": {"a": {"argv": ["x"], "retry_codes": [7, 7]}}},
            {"tasks": {"a": {"argv": ["x"], "unexpected": True}}},
        ):
            with self.subTest(invalid=invalid):
                self.assertFalse(validator.is_valid(invalid))


if __name__ == "__main__":
    unittest.main()
