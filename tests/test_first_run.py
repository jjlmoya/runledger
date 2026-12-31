import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.check_first_run import GuideBlocks, ROOT, guide_blocks, published_guide


class FirstRunGuideTests(unittest.TestCase):
    def test_guide_has_install_and_run_commands_for_both_platforms(self):
        blocks = guide_blocks()
        for platform in ("posix", "windows"):
            self.assertIn("sys.version_info", blocks[f"{platform}-install"])
            self.assertIn("runledger run", blocks[f"{platform}-run"])
            self.assertEqual(blocks[f"{platform}-run"].count("runledger run"), 2)

    def test_duplicate_blocks_are_rejected(self):
        parser = GuideBlocks()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parser.feed('<pre data-guide="posix-install">one</pre><pre data-guide="posix-install">two</pre>')

    def test_published_guide_must_match_trusted_commands(self):
        source = (ROOT / "website/get-started.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.7")
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=source.encode())):
            blocks, url, version = published_guide()
        self.assertEqual(version, "0.8.7")
        self.assertIn(url, blocks["posix-install"])
        tampered = source.replace(".venv/bin/python -m runledger init", "echo unexpected; .venv/bin/python -m runledger init")
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=tampered.encode())):
            with self.assertRaisesRegex(ValueError, "differ"):
                published_guide()

    def test_published_guide_rejects_mismatched_release_urls(self):
        source = (ROOT / "website/get-started.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.7")
        source = source.replace("runledger-0.8.7-py3", "runledger-0.8.6-py3", 1)
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=source.encode())):
            with self.assertRaises(ValueError):
                published_guide()

    @unittest.skipIf(os.name == "nt", "POSIX shell guard")
    def test_old_python_does_not_create_a_virtual_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            python = root / "python3"
            python.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$CALLS"\n'
                              'case "$1" in --version) exit 0;; -c) exit 1;; *) exit 99;; esac\n',
                              encoding="utf-8")
            python.chmod(0o755)
            calls = root / "calls"
            env = {**os.environ, "PATH": str(root), "CALLS": str(calls)}
            result = subprocess.run(["/bin/sh", "-c", guide_blocks()["posix-install"]], cwd=root,
                                    env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls.read_text().splitlines(), ["--version", "-c"])
            self.assertFalse((root / ".venv").exists())


if __name__ == "__main__":
    unittest.main()
