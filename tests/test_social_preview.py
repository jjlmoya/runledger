import tempfile
import unittest
from pathlib import Path

from tools.build_social_preview import DESTINATION, SOURCE, png_dimensions


class SocialPreviewTests(unittest.TestCase):
    def test_checked_in_preview_has_social_dimensions_and_real_dashboard(self):
        self.assertEqual(png_dimensions(DESTINATION), (1280, 640))
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("../docs/screenshots/overview.jpg", source)
        self.assertIn("Actual Runledger dashboard", source)

    def test_rejects_non_png_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "invalid.png"
            path.write_bytes(b"not an image")
            with self.assertRaises(ValueError):
                png_dimensions(path)
