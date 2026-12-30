"""Select verified outputs from an earlier failed execution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .fingerprint import file_modes, hash_files
from .model import Task, Workflow, WorkflowError
from .storage import show_run


def resume_targets(identifier: str, workflow: Workflow) -> list[str]:
    """Recover the original requested targets when no new targets were supplied."""
    record = show_run(identifier, workflow.root)
    if record.get("status") not in ("failed", "interrupted"):
        raise WorkflowError("Solo se pueden reanudar ejecuciones fallidas o interrumpidas")
    source = record.get("workflow")
    if not isinstance(source, dict) or source.get("file") != workflow.source_name:
        raise WorkflowError("La ejecución pertenece a otro flujo")
    targets = record.get("targets")
    if targets == []:
        targets = record.get("planned_tasks")
    if not isinstance(targets, list) or not targets or any(
        not isinstance(name, str) or name not in workflow.tasks for name in targets
    ):
        raise WorkflowError("Las tareas solicitadas ya no están disponibles en el flujo")
    return targets


def load_candidates(identifier: str | None, root: Path) -> dict[str, dict[str, Any]]:
    if identifier is None:
        return {}
    record = show_run(identifier, root)
    if record.get("status") not in ("failed", "interrupted"):
        raise WorkflowError("Solo se pueden reanudar ejecuciones fallidas o interrumpidas")
    names = [task["name"] for task in record["tasks"]]
    if len(names) != len(set(names)):
        raise WorkflowError("La ejecución contiene nombres de tarea duplicados")
    return {
        task["name"]: {"run_id": record["id"], "task": task}
        for task in record["tasks"]
        if task.get("status") in ("succeeded", "cached", "restored", "resumed")
    }


def matches(candidate: dict[str, Any] | None, workflow: Workflow, task: Task,
            fingerprint: str) -> bool:
    if not candidate or not task.outputs:
        return False
    previous = candidate["task"]
    if previous.get("fingerprint") != fingerprint:
        return False
    try:
        return (previous.get("outputs") == hash_files(workflow, task.outputs)
                and previous.get("output_modes") == file_modes(workflow, task.outputs))
    except (OSError, WorkflowError):
        return False
