"""Predict cache reuse without running commands or modifying project state."""

from __future__ import annotations

from typing import Any

from .cache import inspect_entry
from .fingerprint import digest_json, file_modes, task_environment, task_snapshot
from .model import Workflow, WorkflowError
from .storage import storage_path


def preview_workflow(workflow: Workflow, targets: list[str] | None = None) -> list[dict[str, Any]]:
    order = workflow.plan(targets)
    cache = storage_path(workflow.root) / "cache"
    known: dict[str, dict[str, Any]] = {}
    results = []
    for name in order:
        task = workflow.tasks[name]
        result: dict[str, Any] = {"name": name}
        results.append(result)
        unknown = [dep for dep in task.depends_on if dep not in known]
        if unknown:
            result.update(status="deferred", reason="dependency_will_run", dependencies=unknown)
            continue
        try:
            snapshot = task_snapshot(workflow, task, known, task_environment(task))
            if snapshot["executable"]["path"] is None:
                result.update(status="blocked", reason="unavailable_executable",
                              error=f"Ejecutable no encontrado o no ejecutable: {task.argv[0]}")
                continue
            fingerprint = digest_json(snapshot)
            result["fingerprint"] = fingerprint
            if not task.cache:
                result.update(status="execute", reason="disabled")
                continue
            decision = inspect_entry(cache / (fingerprint + ".json"), workflow, task)
            result.update(reason=decision.reason, paths=list(decision.paths))
            if decision.reason == "hit" and decision.record is not None:
                result["status"] = "cached"
                known[name] = {"fingerprint": fingerprint, "outputs": decision.record["outputs"],
                               "output_modes": decision.record.get("modes")}
                # Older cache entries have no recorded modes, so read the current files.
                if known[name]["output_modes"] is None:
                    known[name]["output_modes"] = file_modes(workflow, task.outputs)
            else:
                result["status"] = "execute"
        except (OSError, WorkflowError) as exc:
            result.update(status="blocked", reason="unavailable_input", error=str(exc))
    return results
