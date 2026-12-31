"""Select verified outputs from an earlier failed execution."""

from __future__ import annotations

import re
from typing import Any

from .fingerprint import file_modes, hash_files
from .model import Task, Workflow, WorkflowError
from .storage import show_run


def _resume_record(identifier: str, workflow: Workflow) -> dict[str, Any]:
    record = show_run(identifier, workflow.root)
    if record.get("status") not in ("failed", "interrupted"):
        raise WorkflowError("Solo se pueden reanudar ejecuciones fallidas o interrumpidas")
    source = record.get("workflow")
    if not isinstance(source, dict) or source.get("file") != workflow.source_name:
        raise WorkflowError("La ejecución pertenece a otro flujo")
    return record


def resume_targets(identifier: str, workflow: Workflow) -> list[str]:
    """Recover the original requested targets when no new targets were supplied."""
    record = _resume_record(identifier, workflow)
    targets = record.get("targets")
    if targets == []:
        targets = record.get("planned_tasks")
    if not isinstance(targets, list) or not targets or any(
        not isinstance(name, str) or name not in workflow.tasks for name in targets
    ):
        raise WorkflowError("Las tareas solicitadas ya no están disponibles en el flujo")
    return targets


def load_candidates(identifier: str | None, workflow: Workflow) -> dict[str, dict[str, Any]]:
    if identifier is None:
        return {}
    record = _resume_record(identifier, workflow)
    names = [task["name"] for task in record["tasks"]]
    if len(names) != len(set(names)):
        raise WorkflowError("La ejecución contiene nombres de tarea duplicados")
    # A reused result is only as trustworthy as its chain back to an executed
    # task. Check the chain before allowing preview or execution to reuse it.
    records = {record["id"]: {task["name"]: task for task in record["tasks"]}}
    verified = set()
    for candidate in record["tasks"]:
        if candidate["status"] not in ("succeeded", "cached", "restored", "resumed") or not candidate["outputs"]:
            continue
        run_id, task = record["id"], candidate
        chain = set()
        while (run_id, task["name"]) not in verified:
            node = (run_id, task["name"])
            if node in chain:
                raise WorkflowError("Referencia circular en el origen de la tarea " + task["name"])
            chain.add(node)
            if task["status"] == "succeeded":
                break
            field = "resumed_from" if task["status"] == "resumed" else "cached_from"
            source = task.get(field)
            if not isinstance(source, str) or not re.fullmatch(r"[0-9a-f]{32}", source):
                raise WorkflowError("Origen de tarea no válido: " + task["name"])
            if source not in records:
                origin = show_run(source, workflow.root)
                origin_names = [item["name"] for item in origin["tasks"]]
                if origin["status"] == "running" or len(origin_names) != len(set(origin_names)):
                    raise WorkflowError("Origen de tarea no válido: " + task["name"])
                records[source] = {item["name"]: item for item in origin["tasks"]}
            previous = records[source].get(task["name"])
            if (previous is None or previous["status"] not in ("succeeded", "cached", "restored", "resumed")
                    or not task.get("fingerprint") or previous.get("fingerprint") != task["fingerprint"]
                    or previous["outputs"] != task["outputs"]
                    or previous.get("output_modes") != task.get("output_modes")):
                raise WorkflowError("Origen de tarea inconsistente: " + task["name"])
            run_id, task = source, previous
        verified.update(chain)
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
