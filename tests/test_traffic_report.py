import copy
import unittest
from unittest.mock import patch

from tools import traffic_report as traffic


def snapshot(observed="2027-01-01T12:00:00+00:00"):
    day = {"timestamp": "2026-12-31T00:00:00Z", "count": 4, "uniques": 2}
    return {
        "repository": traffic.REPOSITORY, "observed_at": observed,
        "views": {"count": 4, "uniques": 2, "views": [day]},
        "clones": {"count": 0, "uniques": 0, "clones": []},
        "referrers": [{"referrer": "github.com", "count": 4, "uniques": 2}],
        "paths": [{"path": "/jjlmoya/runledger", "count": 4, "uniques": 2}],
    }


class TrafficReportTests(unittest.TestCase):
    def test_collection_uses_only_read_endpoints(self):
        data = snapshot()
        responses = [data["views"], data["clones"], data["referrers"], data["paths"]]
        with patch.object(traffic, "github_json", side_effect=responses) as api:
            collected = traffic.collect()
        self.assertEqual(collected["views"], data["views"])
        self.assertEqual([call.args[0] for call in api.call_args_list], [
            f"repos/{traffic.REPOSITORY}/traffic/{suffix}"
            for suffix in ("views", "clones", "popular/referrers", "popular/paths")
        ])

    def test_compare_overlapping_windows_without_adding_uniques(self):
        before = snapshot()
        after = copy.deepcopy(before)
        after["observed_at"] = "2027-01-02T12:00:00Z"
        after["views"]["views"][0]["count"] = 5
        after["views"]["views"].append({"timestamp": "2027-01-01T00:00:00Z", "count": 2, "uniques": 1})
        changes = traffic.compare(before, after)
        self.assertEqual(changes["views"], [
            {"date": "2026-12-31", "before": (4, 2), "after": (5, 2)},
            {"date": "2027-01-01", "before": None, "after": (2, 1)},
        ])
        self.assertEqual(changes["clones"], [])
        self.assertIn("cannot be added", traffic.markdown(after, before))

    def test_expired_days_are_not_negative_events(self):
        before = snapshot()
        after = copy.deepcopy(before)
        after["observed_at"] = "2027-01-20T12:00:00Z"
        after["views"] = {"count": 0, "uniques": 0, "views": []}
        self.assertEqual(traffic.compare(before, after)["views"][0]["after"], None)

    def test_rejects_bad_snapshots_and_reversed_time(self):
        for mutate in (
            lambda s: s.update(repository="other/repo"),
            lambda s: s.update(observed_at="2027-01-01"),
            lambda s: s["views"].update(count=True),
            lambda s: s["views"].update(uniques=5),
            lambda s: s["views"]["views"].append(s["views"]["views"][0]),
            lambda s: s.update(paths=[{"path": "/", "count": -1, "uniques": 0}]),
        ):
            with self.subTest(mutate=mutate):
                bad = snapshot()
                mutate(bad)
                with self.assertRaises(ValueError):
                    traffic.validate(bad)
        with self.assertRaises(ValueError):
            traffic.compare(snapshot("2027-01-02T00:00:00Z"), snapshot())

    def test_report_labels_local_traffic_and_empty_lists(self):
        data = snapshot()
        data["referrers"] = []
        report = traffic.markdown(data)
        self.assertIn("Local GitHub traffic", report)
        self.assertIn("No entries returned", report)
        self.assertIn("/jjlmoya/runledger", report)


if __name__ == "__main__":
    unittest.main()
