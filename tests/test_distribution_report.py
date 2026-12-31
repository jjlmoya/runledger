from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import distribution_report as report


class DistributionReportTests(unittest.TestCase):
    def snapshot(self):
        return {"repository": report.REPOSITORY, "observed_at": "2026-01-01T00:00:00+00:00",
                "stars": 2, "forks": 1, "open_issues_and_prs": 3,
                "releases": [{"tag": "v1", "published_at": "2026-01-01T00:00:00Z",
                              "assets": [{"name": "a.whl", "downloads": 4},
                                         {"name": "old.zip", "downloads": 2}]}]}

    def test_checked_in_baseline_is_valid(self):
        path = Path(__file__).resolve().parents[1] / "docs/distribution-baseline.json"
        observed, assets = report.validate_snapshot(json.loads(path.read_text(encoding="utf-8")))
        self.assertIsNotNone(observed.tzinfo)
        self.assertTrue(assets)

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

    def test_compares_changed_new_and_removed_assets_without_inferring_users(self):
        baseline = self.snapshot()
        current = deepcopy(baseline)
        current.update(observed_at="2026-01-02T00:00:00Z", stars=3, open_issues_and_prs=1)
        current["releases"][0]["assets"] = [{"name": "a.whl", "downloads": 6}, {"name": "new.zip", "downloads": 0}]
        result = report.compare_snapshots(baseline, current)
        self.assertEqual(result["metrics"]["stars"]["delta"], 1)
        self.assertEqual(result["metrics"]["open_issues_and_prs"]["delta"], -2)
        self.assertEqual([(a["name"], a["before"], a["after"], a["delta"]) for a in result["assets"]],
                         [("a.whl", 4, 6, 2), ("new.zip", None, 0, None), ("old.zip", 2, None, None)])
        self.assertIn("do not identify users", report.comparison_markdown(result))

    def test_rejects_invalid_or_future_baselines(self):
        current = self.snapshot()
        for field, value in (("repository", "other/repo"), ("stars", True), ("forks", -1),
                             ("observed_at", "2026-01-01"), ("releases", None)):
            baseline = deepcopy(current)
            baseline[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.compare_snapshots(baseline, current)
        baseline = deepcopy(current)
        baseline["observed_at"] = "2026-01-02T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "newer"):
            report.compare_snapshots(baseline, current)
        baseline = deepcopy(current)
        baseline["releases"][0]["assets"].append({"name": "a.whl", "downloads": 0})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            report.compare_snapshots(baseline, current)

    def test_cli_saves_new_snapshot_and_compares_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps(self.snapshot()), encoding="utf-8")
            current = self.snapshot()
            current["observed_at"] = "2026-01-02T00:00:00Z"
            destination = root / "current.json"
            output = io.StringIO()
            args = ["report", "--compare", str(baseline), "--snapshot", str(destination), "--json"]
            with patch.object(report, "collect", return_value=current), patch("sys.argv", args), redirect_stdout(output):
                report.main()
            self.assertEqual(json.loads(destination.read_text()), current)
            self.assertEqual(json.loads(output.getvalue())["comparison"]["metrics"]["stars"]["delta"], 0)
            with (patch.object(report, "collect", return_value=current), patch("sys.argv", args),
                  redirect_stderr(io.StringIO()), self.assertRaises(SystemExit)):
                report.main()
            self.assertEqual(json.loads(destination.read_text()), current)


if __name__ == "__main__":
    unittest.main()
