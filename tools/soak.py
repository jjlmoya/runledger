"""Exercise generated workflows against an independent arithmetic reference."""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from runledger.engine import run_workflow
from runledger.maintenance import prune_artifacts
from runledger.model import load_workflow
from runledger.verify import verify_run

TASK_SCRIPT = """\
import sys
from pathlib import Path

name, offset, *dependencies = sys.argv[1:]
value = int(Path("value.txt").read_text()) + int(offset)
value += sum(int(Path("out", dep + ".txt").read_text()) for dep in dependencies)
Path("out").mkdir(exist_ok=True)
Path("out", name + ".txt").write_text(str(value))
"""


def run_case(seed: int, jobs: int, max_tasks: int) -> None:
    rng = random.Random(seed)
    count = rng.randint(2, max_tasks)
    graph: dict[str, list[str]] = {}
    offsets: dict[str, int] = {}
    for i in range(count):
        name = f"t{i}"
        graph[name] = [f"t{j}" for j in range(i) if rng.random() < 0.3]
        offsets[name] = rng.randint(1, 9)

    with tempfile.TemporaryDirectory(prefix="runledger-soak-") as directory:
        root = Path(directory).resolve()
        (root / "task.py").write_text(TASK_SCRIPT, encoding="utf-8")
        (root / "value.txt").write_text("1", encoding="utf-8")
        names = list(graph)
        rng.shuffle(names)
        tasks = {
            name: {
                "argv": [sys.executable, "task.py", name, str(offsets[name]), *graph[name]],
                "depends_on": graph[name],
                "inputs": ["task.py", "value.txt", *(f"out/{dep}.txt" for dep in graph[name])],
                "outputs": [f"out/{name}.txt"],
                "cache": True,
                "timeout": 30,
            }
            for name in names
        }
        manifest = root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        workflow = load_workflow(manifest)

        def check_values(base: int) -> None:
            expected = {}
            for name, dependencies in graph.items():
                expected[name] = base + offsets[name] + sum(expected[dep] for dep in dependencies)
                actual = int((root / "out" / f"{name}.txt").read_text())
                if actual != expected[name]:
                    raise AssertionError(f"{name}: expected {expected[name]}, got {actual}")

        def execute(**options):
            result = run_workflow(workflow, **options)
            if result["status"] != "succeeded":
                raise AssertionError(f"Run failed: {result}")
            verification = verify_run(result["id"], root)
            if verification["status"] != "verified":
                raise AssertionError(f"Verification failed: {verification}")
            return result

        execute(use_cache=False)
        check_values(1)
        execute(use_cache=False, jobs=jobs)
        check_values(1)
        cached = execute(jobs=jobs)
        if any(task["status"] != "cached" for task in cached["tasks"]):
            raise AssertionError(f"Expected cache hits: {cached}")
        removed = set(rng.sample(list(graph), rng.randint(1, count)))
        for name in removed:
            (root / "out" / f"{name}.txt").unlink()
        restored = execute(jobs=jobs, restore=True)
        for task in restored["tasks"]:
            expected_status = "restored" if task["name"] in removed else "cached"
            if task["status"] != expected_status:
                raise AssertionError(f"Expected {expected_status}: {task}")
        check_values(1)
        (root / "value.txt").write_text("2", encoding="utf-8")
        updated = execute(jobs=jobs)
        if any(task["status"] != "succeeded" for task in updated["tasks"]):
            raise AssertionError(f"Expected invalidated cache: {updated}")
        check_values(2)
        if prune_artifacts(root)["files"]:
            raise AssertionError("Referenced artifacts were marked for pruning")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--max-tasks", type=int, default=8)
    args = parser.parse_args()
    if args.cases < 1 or args.jobs < 1 or args.max_tasks < 2:
        parser.error("cases y jobs deben ser positivos y max-tasks debe ser al menos 2")
    for seed in range(args.seed, args.seed + args.cases):
        try:
            run_case(seed, args.jobs, args.max_tasks)
        except Exception:
            print(f"Failed seed {seed}. Reproduce with --cases 1 --seed {seed} "
                  f"--jobs {args.jobs} --max-tasks {args.max_tasks}", file=sys.stderr, flush=True)
            raise
        print(f"Passed seed {seed}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
