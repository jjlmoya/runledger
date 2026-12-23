import unittest

from tools.soak import run_case


class SoakSmokeTests(unittest.TestCase):
    def test_generated_workflow(self):
        run_case(seed=42, jobs=3, max_tasks=4)


if __name__ == "__main__":
    unittest.main()
