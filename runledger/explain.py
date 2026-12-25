"""Compare a read-only workflow preview with a recorded run."""

from __future__ import annotations

from typing import Any

from .fingerprint import digest_json, file_modes, hash_files, snapshot_provenance, task_environment, task_snapshot
from .model import Workflow, WorkflowError
from .preview import preview_workflow
from .storage import show_run


def explain_workflow(workflow: Workflow, baseline: str, targets: list[str] | None = None) -> dict[str, Any]:
    """Explain fingerprint changes without running commands or revealing environment values."""
    record = show_run(baseline, workflow.root)
    previous = {}
    for task in record["tasks"]:
        if task["name"] in previous:
            raise WorkflowError(f"Tarea duplicada en el registro: {task['name']}")
        previous[task["name"]] = task

    preview = preview_workflow(workflow, targets)
    known: dict[str, dict[str, Any]] = {}
    results = []
    for item in preview:
        name = item["name"]
        task = workflow.tasks[name]
        result = {"name": name, "preview": item["status"], "reason": item.get("reason"),
                  "baseline_status": previous.get(name, {}).get("status"), "fields": [], "paths": {}}
        results.append(result)
        if item["status"] in ("blocked", "deferred"):
            result["comparison"] = "unavailable"
            continue
        try:
            snapshot = task_snapshot(workflow, task, known, task_environment(task))
            fingerprint = digest_json(snapshot)
            if fingerprint != item.get("fingerprint"):
                result["comparison"] = "changed_during_preview"
                continue
            old = previous.get(name)
            provenance = old.get("provenance") if old else None
            if old is None:
                result["comparison"] = "no_baseline_task"
            elif not isinstance(provenance, dict) or not old.get("fingerprint"):
                result["comparison"] = "unavailable"
            else:
                current = snapshot_provenance(task, snapshot)
                missing = object()
                fields = []
                for field in sorted(provenance.keys() | current.keys()):
                    before, after = provenance.get(field, missing), current.get(field, missing)
                    if before == after:
                        continue
                    fields.append("environment" if field.startswith("environment_") else field)
                    if field in ("inputs", "input_modes", "dependencies") and isinstance(before, dict) and isinstance(after, dict):
                        paths = sorted(key for key in before.keys() | after.keys()
                                       if before.get(key, missing) != after.get(key, missing))
                        if paths:
                            result["paths"][field] = paths
                result["fields"] = sorted(set(fields))
                result["comparison"] = "same" if old["fingerprint"] == fingerprint else "different"
            if item["status"] in ("cached", "resumed"):
                known[name] = {"fingerprint": fingerprint, "outputs": hash_files(workflow, task.outputs),
                               "output_modes": file_modes(workflow, task.outputs)}
        except (OSError, WorkflowError, KeyError) as exc:
            result.update(comparison="unavailable", error=str(exc))
    return {"baseline": record["id"], "tasks": results}
