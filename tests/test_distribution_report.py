import unittest
from unittest.mock import patch

from tools import distribution_report as report


class DistributionReportTests(unittest.TestCase):
    def test_collects_public_releases_across_pages(self):
        repository = {"private": False, "stargazers_count": 3, "forks_count": 1, "open_issues_count": 2}
        release = {"draft": False, "tag_name": "v1", "published_at": "2026-01-01T00:00:00Z",
                   "assets": [{"name": "package.whl", "download_count": 7}]}
        with patch.object(report, "github_json", side_effect=[repository, [[release], [{"draft": True}]]]):
            result = report.collect()
        self.assertEqual(result["stars"], 3)
        self.assertEqual(len(result["releases"]), 1)
        self.assertEqual(result["releases"][0]["assets"][0]["downloads"], 7)
        self.assertIn("do not measure unique users", report.markdown(result))

    def test_rejects_private_repository(self):
        with patch.object(report, "github_json", return_value={"private": True}):
            with self.assertRaisesRegex(ValueError, "public repository"):
                report.collect()

    def test_rejects_unexpected_pagination_shape(self):
        with patch.object(report, "github_json", side_effect=[{"private": False}, {"message": "error"}]):
            with self.assertRaisesRegex(ValueError, "release response"):
                report.collect()


if __name__ == "__main__":
    unittest.main()
