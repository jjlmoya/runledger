import os
import subprocess
import sys
import unittest


class CliHelpTests(unittest.TestCase):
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
        self.assertIn("Markdown report language", self.help("report"))
        self.assertIn("Idioma del informe Markdown", self.help("report", language="es"))
        self.assertIn("Ejecuta y registra flujos locales.", self.help(language="es"))

    def test_nested_help_in_both_languages(self):
        for language in ("en", "es"):
            for args in (("bundle", "export"), ("plan",), ("run",), ("preview",), ("timing",)):
                with self.subTest(language=language, args=args):
                    self.assertIn("usage: runledger", self.help(*args, language=language))


if __name__ == "__main__":
    unittest.main()
