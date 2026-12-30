"""Run unittest discovery and report the slowest tests for CI diagnostics."""

from __future__ import annotations

import argparse
import sys
import time
import unittest


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timings: list[tuple[float, str]] = []

    def startTest(self, test):
        self.started = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        self.timings.append((time.perf_counter() - self.started, test.id()))
        super().stopTest(test)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-directory", default="tests")
    parser.add_argument("--pattern", default="test*.py")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be positive")
    try:
        suite = unittest.defaultTestLoader.discover(args.start_directory, pattern=args.pattern)
    except (ImportError, OSError) as exc:
        print(f"Test discovery failed: {exc}", file=sys.stderr)
        return 2
    if not suite.countTestCases():
        print("No tests discovered", file=sys.stderr)
        return 1
    result = unittest.TextTestRunner(verbosity=2, resultclass=TimedResult).run(suite)
    print(f"\nSlowest {args.top} tests", file=sys.stderr)
    for elapsed, name in sorted(result.timings, reverse=True)[:args.top]:
        print(f"{elapsed:.3f}s  {name}", file=sys.stderr)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
