"""Schedule independent tasks with a bounded worker pool."""

from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable

from .artifacts import ArtifactStore
from .cache import OriginRecords
from .control import Cancellation
from .execution import execute_task
from .model import Workflow
from .storage import write_json


def new_result(name: str) -> dict[str, Any]:
    return {
        "name": name, "status": "running", "fingerprint": None,
        "outputs": {}, "returncode": None, "cache": {"reason": "not_checked", "paths": []},
    }


def run_parallel(
    workflow: Workflow, order: list[str], jobs: int, record: dict[str, Any],
    record_path: Path, run_dir: Path, cache: Path, artifacts: ArtifactStore,
    *, use_cache: bool, restore: bool, candidates: dict[str, dict[str, Any]], origins: OriginRecords,
    cancelled: Cancellation, emit: Callable[..., None], keep_going: bool = False,
    force: frozenset[str] = frozenset(),
) -> bool:
    pending = set(order)
    completed: dict[str, dict[str, Any]] = {}
    running = {}
    held_resources: set[str] = set()
    failed = False
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        try:
            while pending or running:
                if not cancelled.is_set() and (not failed or keep_going):
                    for name in order:
                        if len(running) >= jobs or cancelled.is_set():
                            break
                        task = workflow.tasks[name]
                        if name not in pending or not all(dep in completed for dep in task.depends_on):
                            continue
                        blocked = [dep for dep in task.depends_on
                                   if completed[dep]["status"] in ("failed", "skipped")]
                        if blocked:
                            pending.remove(name)
                            result = new_result(name)
                            result.update(status="skipped", blocked_by=blocked, depends_on=list(task.depends_on))
                            record["tasks"].append(result)
                            completed[name] = result
                            write_json(record_path, record)
                            emit("task_finished", task=name, status="skipped", elapsed_seconds=None, returncode=None)
                            continue
                        # Acquire all resources together, before occupying a worker.
                        if held_resources.intersection(task.resources):
                            continue
                        pending.remove(name)
                        held_resources.update(task.resources)
                        result = new_result(name)
                        placeholder = new_result(name)
                        record["tasks"].append(placeholder)
                        write_json(record_path, record)
                        emit("task_started", task=name)
                        dependencies = {dep: completed[dep] for dep in task.depends_on}
                        future = pool.submit(
                            execute_task, workflow, task, dependencies, run_dir, cache,
                            artifacts, record["id"], result, use_cache=use_cache, restore=restore,
                            resume_candidate=candidates.get(name), cancelled=cancelled, origins=origins,
                            force=name in force,
                        )
                        running[future] = placeholder
                if not running:
                    break
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                finished = []
                for future in done:
                    placeholder = running.pop(future)
                    held_resources.difference_update(workflow.tasks[placeholder["name"]].resources)
                    result = future.result()
                    placeholder.update(result)
                    completed[result["name"]] = result
                    finished.append(result)
                    if result["status"] == "interrupted":
                        cancelled.set()
                    if result["status"] in ("failed", "interrupted"):
                        failed = True
                write_json(record_path, record)
                for result in finished:
                    emit("task_finished", task=result["name"], status=result["status"],
                         elapsed_seconds=result.get("elapsed_seconds"), returncode=result.get("returncode"))
        except BaseException:
            cancelled.set()
            raise
    positions = {name: index for index, name in enumerate(order)}
    record["tasks"].sort(key=lambda item: positions[item["name"]])
    return not failed and not pending
