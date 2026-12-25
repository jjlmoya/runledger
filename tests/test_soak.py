import random
import tempfile
import unittest
from pathlib import Path

from tools.soak import check_resources, run_case


class SoakSmokeTests(unittest.TestCase):
    def test_resource_checks_with_different_worker_limits(self):
        for jobs, count in ((1, 2), (2, 5), (6, 8)):
            with self.subTest(jobs=jobs, count=count), tempfile.TemporaryDirectory() as directory:
                check_resources(Path(directory) / "resources", random.Random(42), jobs, count)

    def test_generated_workflow(self):
        run_case(seed=42, jobs=3, max_tasks=4)


if __name__ == "__main__":
    unittest.main()
