"""Execute a validated workflow and persist its history."""

from __future__ import annotations

import uuid
from typing import Any

from .artifacts import ArtifactStore
from .execution import execute_task
from .model import Workflow, WorkflowError
from .storage import now, run_lock, storage_path, write_json


def run_workflow(
    workflow: Workflow, targets: list[str] | None = None, *, use_cache: bool = True,
    restore: bool = False,
) -> dict[str, Any]:
    if restore and not use_cache:
        raise WorkflowError("No se puede restaurar con la caché desactivada")
    order = workflow.plan(targets)
    storage = storage_path(workflow.root)
    with run_lock(storage):
        runs = storage / "runs"
        cache = storage / "cache"
        artifacts = ArtifactStore(storage)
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
                result: dict[str, Any] = {
                    "name": name, "status": "running", "fingerprint": None,
                    "outputs": {}, "returncode": None, "cache": {"reason": "not_checked", "paths": []},
                }
                record["tasks"].append(result)
                write_json(record_path, record)
                try:
                    execute_task(
                        workflow, task, previous, run_dir, cache, artifacts, run_id,
                        result, use_cache=use_cache, restore=restore,
                    )
                finally:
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


