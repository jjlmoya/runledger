"""Exercise generated workflows against an independent arithmetic reference."""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from runledger.engine import run_workflow
from runledger.audit import audit_state
from runledger.maintenance import prune_artifacts
from runledger.model import load_workflow
from runledger.preview import preview_workflow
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

        failure_root = root / "failure-case"
        failure_root.mkdir()
        failure_tasks = {
            "fail": {"argv": [sys.executable, "-c", "pass"], "inputs": ["gate.txt"]},
            "blocked": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('out').mkdir(exist_ok=True); Path('out/blocked.txt').write_text('bad')"],
                "depends_on": ["fail"], "outputs": ["out/blocked.txt"],
            },
            "independent": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; Path('out').mkdir(exist_ok=True); Path('out/independent.txt').write_text('ok')"],
                "outputs": ["out/independent.txt"], "cache": True,
            },
            "later": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path; assert Path('out/independent.txt').read_text() == 'ok'; "
                         "Path('out/later.txt').write_text('done')"],
                "depends_on": ["independent"], "inputs": ["out/independent.txt"],
                "outputs": ["out/later.txt"], "cache": True,
            },
        }
        failure_items = list(failure_tasks.items())
        rng.shuffle(failure_items)
        failure_manifest = failure_root / "failure.json"
        failure_manifest.write_text(json.dumps({"tasks": dict(failure_items)}), encoding="utf-8")
        failure_workflow = load_workflow(failure_manifest)

        failed = run_workflow(failure_workflow, jobs=jobs, keep_going=True)
        statuses = {task["name"]: task["status"] for task in failed["tasks"]}
        if statuses != {"fail": "failed", "blocked": "skipped",
                        "independent": "succeeded", "later": "succeeded"}:
            raise AssertionError(f"Keep-going states are incorrect: {statuses}")
        blocked = next(task for task in failed["tasks"] if task["name"] == "blocked")
        if blocked.get("blocked_by") != ["fail"] or (failure_root / "out" / "blocked.txt").exists():
            raise AssertionError(f"Blocked task was executed: {blocked}")
        if audit_state(failure_root)["status"] != "ok":
            raise AssertionError("Keep-going history failed its integrity audit")

        (failure_root / "gate.txt").write_text("ready", encoding="utf-8")
        resumed = run_workflow(failure_workflow, jobs=jobs, resume=failed["id"], keep_going=True)
        resumed_statuses = {task["name"]: task["status"] for task in resumed["tasks"]}
        if resumed["status"] != "succeeded" or resumed_statuses["independent"] != "resumed":
            raise AssertionError(f"Keep-going resume failed: {resumed_statuses}")
        if verify_run(resumed["id"], failure_root)["status"] != "verified":
            raise AssertionError("Resumed outputs failed verification")

        (failure_root / "out" / "independent.txt").unlink()
        preview = preview_workflow(failure_workflow, restore=True)
        preview_statuses = {task["name"]: task["status"] for task in preview}
        if preview_statuses != {"fail": "execute", "blocked": "deferred",
                                "independent": "restorable", "later": "deferred"}:
            raise AssertionError(f"Restore preview is incorrect: {preview_statuses}")
        restored = run_workflow(failure_workflow, jobs=jobs, restore=True)
        restored_statuses = {task["name"]: task["status"] for task in restored["tasks"]}
        if restored["status"] != "succeeded" or restored_statuses["independent"] != "restored":
            raise AssertionError(f"Restoration after resume failed: {restored_statuses}")
        if verify_run(restored["id"], failure_root)["status"] != "verified":
            raise AssertionError("Restored outputs failed verification")
        if audit_state(failure_root)["status"] != "ok" or prune_artifacts(failure_root)["files"]:
            raise AssertionError("Combined recovery flow failed its integrity checks")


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
