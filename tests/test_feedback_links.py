"""Check that public feedback links point to the intended issue templates."""

from pathlib import Path
import re
import unittest
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ISSUES = "https://github.com/jjlmoya/runledger/issues/new"


class FeedbackLinkTests(unittest.TestCase):
    def test_public_links_match_templates(self):
        sources = {
            "README.md": {"first-run.md", "use-case.md"},
            "CONTRIBUTING.md": {"first-run.md", "use-case.md"},
            "website/get-started.html": {"first-run.md"},
            "website/index.html": {"use-case.md"},
        }
        for source, expected in sources.items():
            text = (ROOT / source).read_text(encoding="utf-8")
            links = re.findall(re.escape(ISSUES) + r'\?[^" )<>]+', text)
            templates = {parse_qs(urlsplit(link).query)["template"][0] for link in links}
            with self.subTest(source=source):
                self.assertEqual(templates, expected)
                for name in templates:
                    template = (ROOT / ".github" / "ISSUE_TEMPLATE" / name).read_text(encoding="utf-8")
                    self.assertTrue(template.startswith("---\n"))
                    header, body = template[4:].split("\n---\n", 1)
                    for key in ("name:", "about:", "title:"):
                        self.assertIn(key, header)
                    self.assertIn("## ", body)
                    self.assertRegex(body.lower(), r"private|credentials|sensitive")


if __name__ == "__main__":
    unittest.main()
