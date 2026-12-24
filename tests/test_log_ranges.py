import unittest

from runledger.logs import attempt_log_ranges
from runledger.model import WorkflowError


class AttemptLogRangeTests(unittest.TestCase):
    def test_selects_exact_byte_ranges(self):
        task = {"attempts": [{"number": 1, "log_ranges": {"stdout": [0, 3], "stderr": [2, 2]}}]}
        self.assertEqual(attempt_log_ranges(task, 1), {"stdout": (0, 3), "stderr": (2, 2)})

    def test_rejects_missing_duplicate_and_invalid_ranges(self):
        valid = {"number": 1, "log_ranges": {"stdout": [0, 3], "stderr": [0, 0]}}
        for attempts in (None, [], [valid, valid], [{"number": 1}],
                         [{"number": 1, "log_ranges": {"stdout": [3, 2], "stderr": [0, 0]}}],
                         [{"number": 1, "log_ranges": {"stdout": [False, 3], "stderr": [0, 0]}}],
                         [{"number": 1, "log_ranges": {"stdout": [0, 3]}}]):
            with self.subTest(attempts=attempts), self.assertRaises(WorkflowError):
                attempt_log_ranges({"attempts": attempts}, 1)


if __name__ == "__main__":
    unittest.main()
