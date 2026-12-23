"""Execute a validated workflow and persist its history."""

from __future__ import annotations

import subprocess
import time
import uuid
from typing import Any

from .cache import CacheDecision, inspect_entry
from .fingerprint import fingerprint_task, hash_files, task_environment
from .model import Task, Workflow, WorkflowError
from .storage import now, run_lock, storage_path, write_json


def run_workflow(
    workflow: Workflow, targets: list[str] | None = None, *, use_cache: bool = True
) -> dict[str, Any]:
    order = workflow.plan(targets)
    storage = storage_path(workflow.root)
    with run_lock(storage):
        runs = storage / "runs"
        cache = storage / "cache"
        runs.mkdir(exist_ok=True)
        cache.mkdir(exist_ok=True)
        run_id = uuid.uuid4().hex
        run_dir = runs / run_id
        run_dir.mkdir()
        record_path = run_dir / "record.json"
        record: dict[str, Any] = {
            "id": run_id, "status": "running", "started_at": now(),
            "finished_at": None, "targets": targets or [], "tasks": [],
        }
        write_json(record_path, record)
        previous: dict[str, dict[str, Any]] = {}
        try:
            for name in order:
                task = workflow.tasks[name]
                started = time.monotonic()
                result: dict[str, Any] = {
                    "name": name, "status": "running", "fingerprint": None,
                    "outputs": {}, "returncode": None, "cache": {"reason": "not_checked", "paths": []},
                }
                record["tasks"].append(result)
                write_json(record_path, record)
                try:
                    env = task_environment(task)
                    fingerprint = fingerprint_task(workflow, task, previous, env)
                    result["fingerprint"] = fingerprint
                    entry = cache / (fingerprint + ".json")
                    if not task.cache:
                        decision = CacheDecision("disabled")
                    elif not use_cache:
                        decision = CacheDecision("forced")
                    else:
                        decision = inspect_entry(entry, workflow, task)
                    result["cache"] = decision.summary()
                    if decision.reason == "hit" and decision.record is not None:
                        result.update(status="cached", outputs=decision.record["outputs"],
                                      cached_from=decision.record["run_id"])
                    else:
                        if task.cache:
                            entry.unlink(missing_ok=True)
                        stdout_path = run_dir / (name + ".stdout")
                        stderr_path = run_dir / (name + ".stderr")
                        result["stdout"] = stdout_path.name
                        result["stderr"] = stderr_path.name
                        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                            completed = subprocess.run(
                                task.argv, cwd=workflow.root, env=env,
                                stdout=stdout, stderr=stderr, timeout=task.timeout,
                                check=False, shell=False,
                            )
                        result["returncode"] = completed.returncode
                        if completed.returncode != 0:
                            raise WorkflowError(f"El comando terminó con código {completed.returncode}")
                        result["outputs"] = hash_files(workflow, task.outputs)
                        result["status"] = "succeeded"
                        if task.cache:
                            write_json(entry, {"run_id": run_id, "outputs": result["outputs"]})
                except (OSError, WorkflowError, subprocess.TimeoutExpired) as exc:
                    result.update(status="failed", error=str(exc))
                finally:
                    result["elapsed_seconds"] = round(time.monotonic() - started, 6)
                    write_json(record_path, record)
                previous[name] = result
                if result["status"] == "failed":
                    record["status"] = "failed"
                    break
            else:
                record["status"] = "succeeded"
        except KeyboardInterrupt:
            record["status"] = "interrupted"
            if record["tasks"] and record["tasks"][-1]["status"] == "running":
                record["tasks"][-1]["status"] = "interrupted"
            raise
        finally:
            record["finished_at"] = now()
            write_json(record_path, record)
        return record


