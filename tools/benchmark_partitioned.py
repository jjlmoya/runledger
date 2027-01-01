"""Measure fresh, cached and partial runs of the partitioned sales example."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from runledger.engine import run_workflow
from runledger.model import load_workflow

ROOT = Path(__file__).resolve().parents[1]


def measure(*, rows: int = 100_000, samples: int = 3) -> dict:
    if type(rows) is not int or not 1 <= rows <= 1_000_000 or type(samples) is not int or not 1 <= samples <= 10:
        raise ValueError("Rows must be 1–1000000 and samples 1–10")
    with tempfile.TemporaryDirectory(prefix="runledger-partitioned-") as temporary:
        project = Path(temporary) / "project"
        shutil.copytree(ROOT / "examples/partitioned-sales", project,
                        ignore=shutil.ignore_patterns("data", "build", ".runledger", "__pycache__"))
        def command(*args):
            subprocess.run([sys.executable, *args], cwd=project, check=True, capture_output=True, timeout=120)

        command("generate.py", "--rows", str(rows))
        workflow = load_workflow(project / "workflow.json")
        def run(expected, *, use_cache=True):
            start = time.perf_counter()
            result = run_workflow(workflow, ["report"], use_cache=use_cache, jobs=1)
            elapsed = time.perf_counter() - start
            actual = {task["name"]: task["status"] for task in result["tasks"]}
            if result["status"] != "succeeded" or actual != expected:
                raise RuntimeError(f"Unexpected benchmark results: {actual}")
            return elapsed

        executed = {"east": "succeeded", "west": "succeeded", "report": "succeeded"}
        reused = dict.fromkeys(executed, "cached")
        partial = {**reused, "east": "succeeded", "report": "succeeded"}
        fresh = run(executed)
        cached = [run(reused) for _ in range(samples)]
        before = (project / "build/report.md").read_bytes()
        command("add_sale.py", "east")
        changed = run(partial)
        report = (project / "build/report.md").read_bytes()
        if report == before:
            raise RuntimeError("The changed sale did not update the report")
        forced = [run(executed, use_cache=False) for _ in range(samples)]
        if (project / "build/report.md").read_bytes() != report:
            raise RuntimeError("Partial and full runs produced different reports")
        system = platform.system()
        return {"rows_per_region": rows, "samples": samples, "jobs": 1, "python": platform.python_version(),
                "system": "macOS" if system == "Darwin" else system, "fresh_seconds": fresh,
                "cached_seconds": statistics.median(cached), "changed_seconds": changed,
                "forced_seconds": statistics.median(forced), "cached_samples": cached,
                "forced_samples": forced, "changed_tasks": partial, "reports_match": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000, help="Rows per region")
    parser.add_argument("--samples", type=int, default=3, help="Repetitions for cached and forced runs")
    args = parser.parse_args()
    try:
        result = measure(rows=args.rows, samples=args.samples)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
