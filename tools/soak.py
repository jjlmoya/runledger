"""Exercise generated workflows against an independent arithmetic reference."""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import zipfile
from pathlib import Path
from threading import Event, Timer

from runledger.engine import run_workflow
from runledger.audit import audit_state
from runledger.bundle import diagnose_bundle, export_bundle, report_bundle, unpack_bundle, verify_bundle
from runledger.fingerprint import digest_file
from runledger.html_report import render_html_report
from runledger.impact import select_affected
from runledger.logs import attempt_log_ranges
from runledger.maintenance import prune_artifacts
from runledger.model import load_workflow
from runledger.preview import preview_workflow
from runledger.schedule import plan_schedule
from runledger.storage import show_run
from runledger.verify import verify_run
from runledger.watch import watch_workflow

TASK_SCRIPT = """\
import sys
from pathlib import Path

name, *dependencies = sys.argv[1:]
offset = int(Path("config", name + ".txt").read_text())
value = int(Path("value.txt").read_text()) + offset
value += sum(int(Path("out", dep + ".txt").read_text()) for dep in dependencies)
Path("out").mkdir(exist_ok=True)
Path("out", name + ".txt").write_text(str(value))
"""


RESOURCE_SCRIPT = """\
import json
import os
import sys
import time
from pathlib import Path

name, *resources = sys.argv[1:]
root = Path(__file__).resolve().parent
if Path.cwd().resolve() != root / "workers" / name:
    raise RuntimeError("Task started in the wrong working directory")
locks = []
try:
    for resource in resources:
        path = root / (".resource-" + resource)
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        locks.append(path)
    start = time.monotonic_ns()
    time.sleep(0.02)
    end = time.monotonic_ns()
    (root / "out").mkdir(exist_ok=True)
    (root / "out" / (name + ".json")).write_text(json.dumps([start, end]))
finally:
    for path in locks:
        path.unlink()
"""


def check_resources(root: Path, rng: random.Random, jobs: int, max_tasks: int) -> None:
    """Check actual resource exclusion against independent process timestamps."""
    root.mkdir()
    (root / "resource.py").write_text(RESOURCE_SCRIPT, encoding="utf-8")
    count = min(max_tasks, 8)
    resources = {"r0": ["db"], "r1": ["db"]}
    for index in range(2, count):
        resources[f"r{index}"] = [name for name in ("db", "network", "browser") if rng.random() < 0.5]
    for name in resources:
        (root / "workers" / name).mkdir(parents=True)
    tasks = {
        name: {"argv": [sys.executable, "../../resource.py", name, *required], "cwd": f"workers/{name}",
               "inputs": ["resource.py"], "outputs": [f"out/{name}.json"],
               "resources": required, "total_timeout": 30}
        for name, required in resources.items()
    }
    manifest = root / "workflow.json"
    manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    workflow = load_workflow(manifest)
    schedule = plan_schedule(workflow, jobs=jobs)
    seen = set()
    for wave in schedule["waves"]:
        held = set()
        if not 0 < len(wave["tasks"]) <= jobs:
            raise AssertionError(f"Invalid schedule capacity: {wave}")
        for name in wave["tasks"]:
            if name in seen or held.intersection(resources[name]):
                raise AssertionError(f"Conflicting schedule: {wave}")
            seen.add(name)
            held.update(resources[name])
    if seen != set(tasks):
        raise AssertionError("Schedule omitted tasks")
    result = run_workflow(workflow, jobs=jobs, use_cache=False)
    if result["status"] != "succeeded":
        raise AssertionError(f"Resource execution failed: {result}")
    if verify_run(result["id"], root, inputs=True)["status"] != "verified":
        raise AssertionError("Resource execution failed input verification")
    intervals = {name: json.loads((root / "out" / f"{name}.json").read_text()) for name in tasks}
    for left, required in resources.items():
        for right in resources:
            if left >= right or not set(required).intersection(resources[right]):
                continue
            a, b = intervals[left], intervals[right]
            if not (a[1] <= b[0] or b[1] <= a[0]):
                raise AssertionError(f"Shared resource overlap: {left} {a}, {right} {b}")
    if list(root.glob(".resource-*")) or audit_state(root)["status"] != "ok":
        raise AssertionError("Resource cleanup or audit failed")


def check_watch(manifest: Path, changed_path: str, new_value: int,
                affected: set[str], jobs: int) -> None:
    """Exercise recovery and incremental selection against the generated graph."""
    original = manifest.read_bytes()
    stop = Event()
    events = []
    finished = []
    expected_kinds = ["watch_run_started", "watch_run_finished", "watch_error", "watch_run_started",
                      "watch_run_finished", "watch_run_started", "watch_run_finished"]

    def receive(event):
        if len(events) >= len(expected_kinds) or event["event"] != expected_kinds[len(events)]:
            raise AssertionError(f"Unexpected watch event after {events}: {event}")
        events.append(event)
        if event["event"] == "watch_error":
            manifest.write_bytes(original)
        elif event["event"] == "watch_run_finished":
            finished.append(event)
            if len(finished) == 1:
                manifest.write_text("{", encoding="utf-8")
            elif len(finished) == 2:
                (manifest.parent / changed_path).write_text(str(new_value), encoding="utf-8")
            else:
                stop.set()

    watchdog = Timer(120, stop.set)
    watchdog.start()
    try:
        watch_workflow(manifest, interval=0.01, debounce=0, jobs=jobs, stop=stop, on_event=receive)
    finally:
        watchdog.cancel()
        manifest.write_bytes(original)
    kinds = [event["event"] for event in events]
    if kinds != expected_kinds:
        raise AssertionError(f"Unexpected watch recovery sequence: {kinds}")
    if (events[-2]["paths"] != [changed_path] or set(events[-2]["targets"]) != affected
            or any(event["status"] != "succeeded" for event in finished)):
        raise AssertionError(f"Watch selection or execution differs: {events}")
    if verify_run(finished[-1]["run_id"], manifest.parent, inputs=True)["status"] != "verified":
        raise AssertionError("Watched run failed input verification")
    record = show_run(finished[-1]["run_id"], manifest.parent)
    statuses = {task["name"]: task["status"] for task in record["tasks"]}
    if any(status != ("succeeded" if name in affected else "cached") for name, status in statuses.items()):
        raise AssertionError(f"Unexpected watched task statuses: {statuses}")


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
        (root / "config").mkdir()
        for name, offset in offsets.items():
            (root / "config" / f"{name}.txt").write_text(str(offset), encoding="utf-8")
        names = list(graph)
        rng.shuffle(names)
        tasks = {
            name: {
                "argv": [sys.executable, "task.py", name, *graph[name]],
                "depends_on": graph[name],
                "inputs": ["task.py", "value.txt", f"config/{name}.txt", *(f"out/{dep}.txt" for dep in graph[name])],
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
        changed = rng.choice(list(graph))
        offsets[changed] += rng.randint(1, 9)
        changed_path = f"config/{changed}.txt"
        (root / changed_path).write_text(str(offsets[changed]), encoding="utf-8")
        expected_affected = {changed}
        for name, dependencies in graph.items():
            if expected_affected.intersection(dependencies):
                expected_affected.add(name)
        selection = select_affected(workflow, None, [changed_path])
        selected = [task["name"] for task in selection["impact"]["tasks"]]
        if set(selected) != expected_affected:
            raise AssertionError(f"Affected tasks differ: {selected} vs {expected_affected}")
        runs_dir = root / ".runledger" / "runs"
        prior_runs = set(runs_dir.iterdir())
        preview = preview_workflow(workflow, targets=selected)
        if {task["name"] for task in preview} != set(workflow.plan(selected)) or set(runs_dir.iterdir()) != prior_runs:
            raise AssertionError("Affected preview changed history or selected an incorrect plan")
        partial = run_workflow(workflow, targets=selected, jobs=jobs)
        statuses = {task["name"]: task["status"] for task in partial["tasks"]}
        expected_statuses = {name: "succeeded" if name in expected_affected else "cached" for name in workflow.plan(selected)}
        if partial["status"] != "succeeded" or statuses != expected_statuses:
            raise AssertionError(f"Affected execution differs: {statuses} vs {expected_statuses}")
        if verify_run(partial["id"], root, inputs=True)["status"] != "verified":
            raise AssertionError("Affected execution failed input verification")
        check_values(2)
        if prune_artifacts(root)["files"]:
            raise AssertionError("Referenced artifacts were marked for pruning")

        offsets[changed] += 1
        check_watch(manifest, changed_path, offsets[changed], expected_affected, jobs)
        check_values(2)

        # Change a source after every task has finished, while the run is
        # still being sealed. The recorded fingerprints must catch the drift.
        def after_tasks(action):
            finished = set()

            def on_event(event):
                if event["event"] == "task_finished":
                    finished.add(event["task"])
                    if len(finished) == count:
                        action()
            return on_event

        drifted = run_workflow(workflow, jobs=jobs, use_cache=False,
                               on_event=after_tasks(lambda: (root / "value.txt").write_text("3", encoding="utf-8")))
        checks = drifted.get("fingerprint_checks", [])
        if (drifted.get("interruption") != "fingerprint_unverified"
                or not any("value.txt" in check.get("paths", []) for check in checks)):
            raise AssertionError("Final fingerprint check missed a changed input")
        recovered = run_workflow(workflow, jobs=jobs, resume=drifted["id"])
        if recovered["status"] != "succeeded":
            raise AssertionError("Run could not recover from changed input")
        check_values(3)

        # A completed output can also change after its producer has finished.
        damaged_name = rng.choice(list(graph))
        damaged_path = f"out/{damaged_name}.txt"
        damaged = run_workflow(workflow, jobs=jobs, use_cache=False,
                               on_event=after_tasks(lambda: (root / damaged_path).write_text("damaged", encoding="utf-8")))
        if (damaged.get("interruption") != "outputs_changed"
                or damaged.get("changed_outputs") != {damaged_name: [damaged_path]}):
            raise AssertionError("Final output check missed a changed output")
        recovered = run_workflow(workflow, jobs=jobs, resume=damaged["id"])
        if recovered["status"] != "succeeded" or verify_run(recovered["id"], root, inputs=True)["status"] != "verified":
            raise AssertionError("Run could not recover from changed output")
        check_values(3)
        if audit_state(root)["status"] != "ok":
            raise AssertionError("Interrupted runs failed their integrity audit")

        # Share the recovered run and validate the extracted files independently
        # of the local artifact store and run history.
        archive = root / "recovered.zip"
        exported = export_bundle(recovered["id"], archive, root, include_artifacts=True)
        verified = verify_bundle(archive, expected_sha256=exported["sha256"])
        if verified["status"] != "verified" or not verified["includes_artifacts"]:
            raise AssertionError("Portable recovery bundle failed verification")
        destination = root / "portable-output"
        unpack_bundle(archive, destination, expected_sha256=exported["sha256"])
        for task in recovered["tasks"]:
            for name, expected_digest in task["outputs"].items():
                if digest_file(destination / name) != expected_digest:
                    raise AssertionError(f"Portable output differs: {name}")

        failure_root = root / "failure-case"
        failure_root.mkdir()
        failure_tasks = {
            "transient": {
                "argv": [sys.executable, "-c",
                         "from pathlib import Path\n"
                         "marker = Path('first')\n"
                         "if not marker.exists():\n"
                         "    marker.touch()\n"
                         "    print('attempt 1', flush=True)\n"
                         "    raise SystemExit(7)\n"
                         "print('attempt 2', flush=True)\n"
                         "Path('out').mkdir(exist_ok=True)\n"
                         "Path('out/transient.txt').write_text('ok')\n"],
                "outputs": ["out/transient.txt"], "cache": True, "retries": 1, "retry_codes": [7],
            },
            "fail": {"argv": [sys.executable, "-c", "pass"], "inputs": ["gate.txt"],
                     "env": {"SOAK_PRIVATE": "private-soak-value"}},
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
                        "independent": "succeeded", "later": "succeeded", "transient": "succeeded"}:
            raise AssertionError(f"Keep-going states are incorrect: {statuses}")
        transient = next(task for task in failed["tasks"] if task["name"] == "transient")
        if [attempt["status"] for attempt in transient["attempts"]] != ["failed", "succeeded"]:
            raise AssertionError(f"Retry states are incorrect: {transient}")
        stdout = (failure_root / ".runledger" / "runs" / failed["id"] / "transient.stdout").read_bytes()
        for number in (1, 2):
            start, end = attempt_log_ranges(transient, number)["stdout"]
            if stdout[start:end].splitlines() != [f"attempt {number}".encode()]:
                raise AssertionError(f"Retry output is incorrect for attempt {number}")
        blocked = next(task for task in failed["tasks"] if task["name"] == "blocked")
        if blocked.get("blocked_by") != ["fail"] or (failure_root / "out" / "blocked.txt").exists():
            raise AssertionError(f"Blocked task was executed: {blocked}")
        if audit_state(failure_root)["status"] != "ok":
            raise AssertionError("Keep-going history failed its integrity audit")

        failure_archive = root / "failure.zip"
        exported_failure = export_bundle(failed["id"], failure_archive, failure_root)
        portable = diagnose_bundle(failure_archive, expected_sha256=exported_failure["sha256"])
        issues = {issue["name"]: issue for issue in portable["issues"]}
        if (issues["fail"]["failure_kind"] != "unavailable_file" or "details" in issues["fail"]
                or issues["blocked"]["causes"] != ["fail"]):
            raise AssertionError(f"Portable failure diagnosis differs: {issues}")
        for report in (render_html_report(failed["id"], failure_root, language="en"),
                       report_bundle(failure_archive, expected_sha256=exported_failure["sha256"],
                                     html=True, language="en")["report"]):
            if ("<h2>Failure diagnosis</h2>" not in report or "Causes fail" not in report
                    or "Check the task&#x27;s input file paths" not in report
                    or "private-soak-value" in report or "gate.txt" in report):
                raise AssertionError("HTML failure diagnosis is incomplete or exposes local details")
        with zipfile.ZipFile(failure_archive) as bundle:
            if any(b"private-soak-value" in bundle.read(name) for name in bundle.namelist()):
                raise AssertionError("Portable failure bundle exposed a local environment value")

        (failure_root / "gate.txt").write_text("ready", encoding="utf-8")
        resumed = run_workflow(failure_workflow, jobs=jobs, resume=failed["id"], keep_going=True)
        resumed_statuses = {task["name"]: task["status"] for task in resumed["tasks"]}
        if resumed["status"] != "succeeded" or any(resumed_statuses[name] != "resumed" for name in ("independent", "transient")):
            raise AssertionError(f"Keep-going resume failed: {resumed_statuses}")
        if verify_run(resumed["id"], failure_root)["status"] != "verified":
            raise AssertionError("Resumed outputs failed verification")

        (failure_root / "out" / "independent.txt").unlink()
        preview = preview_workflow(failure_workflow, restore=True)
        preview_statuses = {task["name"]: task["status"] for task in preview}
        if preview_statuses != {"fail": "execute", "blocked": "deferred",
                                "independent": "restorable", "later": "cached", "transient": "cached"}:
            raise AssertionError(f"Restore preview is incorrect: {preview_statuses}")
        restored = run_workflow(failure_workflow, jobs=jobs, restore=True)
        restored_statuses = {task["name"]: task["status"] for task in restored["tasks"]}
        if restored["status"] != "succeeded" or restored_statuses["independent"] != "restored":
            raise AssertionError(f"Restoration after resume failed: {restored_statuses}")
        if verify_run(restored["id"], failure_root)["status"] != "verified":
            raise AssertionError("Restored outputs failed verification")
        if audit_state(failure_root)["status"] != "ok" or prune_artifacts(failure_root)["files"]:
            raise AssertionError("Combined recovery flow failed its integrity checks")

        check_resources(root / "resource-case", rng, jobs, max_tasks)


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
