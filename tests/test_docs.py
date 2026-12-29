import contextlib
import io
import re
import shlex
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

from runledger.cli import _parser


ROOT = Path(__file__).resolve().parents[1]


class DocumentationTests(unittest.TestCase):
    def test_readme_quickstart_commands_match_cli(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        commands = []
        for line in readme.splitlines():
            words = shlex.split(line) if line.startswith(("python3 -m runledger ", "py -3 -m runledger ")) else []
            if words:
                commands.append(words[words.index("runledger") + 1:])
        self.assertIn(["dashboard"], commands)
        self.assertIn(["init", "my-project", "--language", "en"], commands)
        for args in commands:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                self.assertIsNotNone(_parser().parse_args(args).command)

    def test_english_guide_commands_match_cli(self):
        guide = (ROOT / "docs" / "usage.en.md").read_text(encoding="utf-8")
        commands = 0
        for line in guide.splitlines():
            if not line.startswith("python -m runledger "):
                continue
            args = shlex.split(line)[3:]
            if ">" in args:
                args = args[:args.index(">")]
            with self.subTest(command=line):
                try:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        _parser().parse_args(args)
                except SystemExit as exc:
                    self.assertEqual(exc.code, 0)
            commands += 1
        self.assertGreaterEqual(commands, 30)

    def test_readme_and_english_guide_local_links_exist(self):
        for document in (ROOT / "README.md", ROOT / "docs" / "usage.en.md"):
            text = document.read_text(encoding="utf-8")
            links = re.findall(r'\]\(([^)]+)\)|(?:href|src)="([^"]+)"', text)
            for pair in links:
                link = pair[0] or pair[1]
                parsed = urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                with self.subTest(document=document.name, link=link):
                    self.assertTrue((document.parent / unquote(parsed.path)).exists())


if __name__ == "__main__":
    unittest.main()
