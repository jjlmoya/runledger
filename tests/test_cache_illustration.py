import unittest
from xml.etree import ElementTree

from tools.build_cache_illustration import DESTINATION, collect, render


class CacheIllustrationTests(unittest.TestCase):
    def test_checked_in_svg_matches_real_runs(self):
        stages = collect()
        svg = render(stages)
        self.assertEqual(DESTINATION.read_text(encoding="utf-8"), svg)
        root = ElementTree.fromstring(svg)
        self.assertEqual(root.attrib["role"], "img")
        self.assertIsNotNone(root.find("{*}title"))
        self.assertIsNotNone(root.find("{*}desc"))
        self.assertNotIn("runledger-illustration-", svg)
        self.assertEqual([status for _, status in stages[1]], ["cached", "cached"])

    def test_render_escapes_task_names(self):
        stages = [[("a<&", "succeeded"), ("report", "succeeded")],
                  [("a<&", "cached"), ("report", "cached")],
                  [("a<&", "succeeded"), ("report", "succeeded")]]
        svg = render(stages)
        self.assertIn("a&lt;&amp;", svg)
        ElementTree.fromstring(svg)


if __name__ == "__main__":
    unittest.main()
