from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import search_visibility as visibility


class SearchVisibilityTests(unittest.TestCase):
    def snapshot(self):
        return {"repository": visibility.REPOSITORY, "observed_at": "2026-01-01T00:00:00Z",
                "sample_size": visibility.SAMPLE_SIZE,
                "queries": {q: {"total_count": 200, "sampled": 100, "incomplete": False, "rank": None}
                            for q in visibility.QUERIES}}

    def test_checked_in_baseline(self):
        path = Path(__file__).resolve().parents[1] / "docs/search-visibility-baseline.json"
        visibility.validate(json.loads(path.read_text(encoding="utf-8")))

    def test_focused_baseline_is_separate_from_general_queries(self):
        path = Path(__file__).resolve().parents[1] / "docs/search-focus-baseline.json"
        focused = json.loads(path.read_text(encoding="utf-8"))
        visibility.validate(focused, visibility.FOCUSED_QUERIES)
        with self.assertRaises(ValueError):
            visibility.validate(focused)
        report = visibility.markdown(focused, queries=visibility.FOCUSED_QUERIES)
        for query in visibility.FOCUSED_QUERIES:
            self.assertIn(query, report)

    def test_focus_flag_uses_focused_queries(self):
        focused = self.snapshot()
        focused["queries"] = {q: {"total_count": 1, "sampled": 1, "incomplete": False, "rank": None}
                              for q in visibility.FOCUSED_QUERIES}
        output = io.StringIO()
        with (patch.object(visibility, "collect", return_value=focused) as collect,
              patch("sys.argv", ["search", "--focus", "--json"]), redirect_stdout(output)):
            visibility.main()
        collect.assert_called_once_with(visibility.FOCUSED_QUERIES)
        self.assertEqual(json.loads(output.getvalue()), focused)

    def test_search_finds_case_insensitive_repository(self):
        response = {"total_count": 3, "incomplete_results": False,
                    "items": [{"full_name": "other/project", "private": False}, {"full_name": "jjlmoya/Runledger", "private": False}]}
        with patch.object(visibility.subprocess, "run") as run:
            run.return_value.stdout = json.dumps(response)
            result = visibility.search("python workflow")
        self.assertEqual(result, {"total_count": 3, "sampled": 2, "incomplete": False, "rank": 2})
        self.assertIn("q=python workflow is:public", run.call_args.args[0])

    def test_rejects_malformed_and_duplicate_search_results(self):
        for items in ([{"full_name": "a/b", "private": False}, {"full_name": "A/B", "private": False}],
                      [{"name": "missing", "private": False}], [{"full_name": "a/b", "private": True}]):
            response = {"total_count": 2, "incomplete_results": False, "items": items}
            with self.subTest(items=items), patch.object(visibility.subprocess, "run") as run:
                run.return_value.stdout = json.dumps(response)
                with self.assertRaises(ValueError):
                    visibility.search("query")

    def test_comparison_distinguishes_rank_missing_and_incomplete(self):
        baseline = self.snapshot()
        current = deepcopy(baseline)
        current["observed_at"] = "2026-01-02T00:00:00Z"
        current["queries"][visibility.QUERIES[0]]["rank"] = 7
        current["queries"][visibility.QUERIES[1]]["incomplete"] = True
        report = visibility.markdown(current, baseline)
        self.assertIn("not in first 100 | #7", report)
        self.assertIn("incomplete search", report)
        with self.assertRaisesRegex(ValueError, "newer"):
            visibility.markdown(baseline, current)

    def test_rejects_invalid_snapshots(self):
        for field, value in (("rank", 0), ("rank", 101), ("rank", True), ("sampled", 201),
                             ("total_count", -1), ("incomplete", None)):
            snapshot = self.snapshot()
            snapshot["queries"][visibility.QUERIES[0]][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                visibility.validate(snapshot)
        snapshot = self.snapshot()
        del snapshot["queries"][visibility.QUERIES[0]]
        with self.assertRaises(ValueError):
            visibility.validate(snapshot)

    def test_cli_writes_new_snapshot_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "snapshot.json"
            with (patch.object(visibility, "collect", return_value=self.snapshot()),
                  patch("sys.argv", ["search", "--snapshot", str(path), "--json"]),
                  redirect_stdout(io.StringIO())):
                visibility.main()
            original = path.read_text(encoding="utf-8")
            self.assertEqual(json.loads(original), self.snapshot())
            with (patch.object(visibility, "collect", return_value=self.snapshot()),
                  patch("sys.argv", ["search", "--snapshot", str(path)]),
                  redirect_stderr(io.StringIO()), self.assertRaises(SystemExit)):
                visibility.main()
            self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
