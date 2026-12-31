"""Compare a read-only workflow preview with a recorded run."""

from __future__ import annotations

from typing import Any

from .model import Workflow, WorkflowError
from .preview import _preview_workflow
from .storage import show_run


def explain_workflow(workflow: Workflow, baseline: str, targets: list[str] | None = None, *,
                     restore: bool = False, resume: str | None = None, use_cache: bool = True) -> dict[str, Any]:
    """Explain fingerprint changes without running commands or revealing environment values."""
    record = show_run(baseline, workflow.root)
    previous = {}
    for task in record["tasks"]:
        if task["name"] in previous:
            raise WorkflowError(f"Tarea duplicada en el registro: {task['name']}")
        previous[task["name"]] = task

    current_provenance: dict[str, dict[str, Any]] = {}
    preview = _preview_workflow(workflow, targets, restore=restore, resume=resume, use_cache=use_cache,
                                provenance=current_provenance)
    results = []
    for item in preview:
        name = item["name"]
        result = {"name": name, "preview": item["status"], "reason": item.get("reason"),
                  "baseline_status": previous.get(name, {}).get("status"), "fields": [], "paths": {}}
        if item.get("patterns"):
            result["patterns"] = item["patterns"]
        results.append(result)
        if item["status"] in ("blocked", "deferred"):
            result["comparison"] = "unavailable"
            continue
        try:
            fingerprint = item["fingerprint"]
            old = previous.get(name)
            provenance = old.get("provenance") if old else None
            if old is None:
                result["comparison"] = "no_baseline_task"
            elif not isinstance(provenance, dict) or not old.get("fingerprint"):
                result["comparison"] = "unavailable"
            else:
                current = current_provenance[name]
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
        except (OSError, WorkflowError, KeyError) as exc:
            result.update(comparison="unavailable", error=str(exc))
    return {"baseline": record["id"], "tasks": results}
