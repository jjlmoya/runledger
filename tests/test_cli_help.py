import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliHelpTests(unittest.TestCase):
    def test_cli_summaries_default_to_english_and_allow_spanish(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"

            def invoke(*args):
                return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)],
                                      capture_output=True, text=True, encoding="utf-8", check=True,
                                      env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout

            self.assertIn("Project created", invoke("init", project))
            self.assertIn("Cache:", invoke("run", project / "workflow.json", "report", "--explain"))
            self.assertIn("caché:", invoke("run", project / "workflow.json", "report", "--explain", "--language", "es"))
            self.assertIn("Proyecto", invoke("init", Path(directory) / "proyecto", "--language", "es"))

    def help(self, *args, language=None):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env.pop("RUNLEDGER_HELP_LANGUAGE", None)
        if language:
            env["RUNLEDGER_HELP_LANGUAGE"] = language
        return subprocess.run([sys.executable, "-m", "runledger", *args, "--help"],
                              env=env, capture_output=True, text=True, encoding="utf-8", check=True).stdout

    def test_default_and_spanish_help(self):
        self.assertIn("Run and record local workflows.", self.help())
        self.assertIn("Run a local workflow", self.help())
        self.assertIn("Report language", self.help("report"))
        self.assertIn("Idioma del informe", self.help("report", language="es"))
        self.assertIn("Ejecuta y registra flujos locales.", self.help(language="es"))

    def test_nested_help_in_both_languages(self):
        for language in ("en", "es"):
            for args in (("bundle", "export"), ("plan",), ("run",), ("preview",), ("timing",)):
                with self.subTest(language=language, args=args):
                    self.assertIn("usage: runledger", self.help(*args, language=language))


if __name__ == "__main__":
    unittest.main()
