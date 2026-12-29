"""Project and validate the limited failure metadata shared in bundles."""

from __future__ import annotations

import re
from typing import Any

from .attempts import display_attempts
from .diagnose import _failure_kind, _KINDS
from .model import WorkflowError

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def project_outcomes(record: dict[str, Any]) -> dict[str, Any]:
    """Exclude commands, paths, exception text, environment values and log ranges."""
    planned = set(record.get("planned_tasks", [task["name"] for task in record["tasks"]]))
    outcomes = {}
    for task in record["tasks"]:
        attempts = [{key: attempt[key] for key in ("number", "status", "returncode")}
                    for attempt in display_attempts(task.get("attempts"))]
        blocked = task.get("blocked_by")
        if (task["status"] != "skipped" or not isinstance(blocked, list) or not blocked
                or any(not isinstance(n, str) or not _NAME.fullmatch(n) or n not in planned for n in blocked)
                or len(set(blocked)) != len(blocked)):
            blocked = None
        outcomes[task["name"]] = {"attempts": attempts, "blocked_by": blocked,
                                  "failure_kind": _failure_kind(task) if task["status"] == "failed" else None}
    return outcomes


def validate_outcomes(outcomes: Any, tasks: list[dict[str, Any]], planned: list[str], graph: Any) -> None:
    """Reject unexpected fields and values before exposing portable metadata."""
    if not isinstance(outcomes, dict) or set(outcomes) != {task["name"] for task in tasks}:
        raise WorkflowError("Resultados de tareas del paquete no válidos")
    by_name = {task["name"]: task for task in tasks}
    for task in tasks:
        item = outcomes[task["name"]]
        if not isinstance(item, dict) or set(item) != {"attempts", "blocked_by", "failure_kind"}:
            raise WorkflowError("Resultado de tarea del paquete no válido")
        kind, blocked, attempts = item["failure_kind"], item["blocked_by"], item["attempts"]
        if ((task["status"] == "failed" and kind not in (*_KINDS, "unknown"))
                or (task["status"] != "failed" and kind is not None)
                or (kind == "exit_code" and (type(task.get("returncode")) is not int or task["returncode"] == 0))
                or (kind == "timeout" and task.get("returncode") is not None)
                or (blocked is not None and (task["status"] != "skipped" or not isinstance(blocked, list)
                    or not blocked or any(not isinstance(n, str) or n not in planned or n == task["name"] for n in blocked)
                    or len(set(blocked)) != len(blocked)
                    or any(n not in by_name or by_name[n]["status"] not in ("failed", "skipped") for n in blocked)
                    or (isinstance(graph, dict) and any(n not in graph[task["name"]] for n in blocked))))
                or not isinstance(attempts, list) or len(attempts) > 11
                or (attempts and task["status"] not in ("succeeded", "failed", "interrupted"))):
            raise WorkflowError("Resultado de tarea del paquete no válido")
        for index, attempt in enumerate(attempts, 1):
            if (not isinstance(attempt, dict) or set(attempt) != {"number", "status", "returncode"}
                    or type(attempt["number"]) is not int or attempt["number"] != index
                    or attempt["status"] not in ("succeeded", "failed", "timeout", "interrupted")
                    or (attempt["returncode"] is not None and (type(attempt["returncode"]) is not int
                        or not -(2 ** 31) <= attempt["returncode"] < 2 ** 32))):
                raise WorkflowError("Intento de tarea del paquete no válido")
            code, status = attempt["returncode"], attempt["status"]
            if ((status == "succeeded" and code != 0)
                    or (status == "failed" and (code is None or code == 0))
                    or (status in ("timeout", "interrupted") and code is not None)
                    or (index < len(attempts) and status not in ("failed", "timeout"))):
                raise WorkflowError("El intento contradice el resultado de la tarea")
        if attempts:
            last = attempts[-1]
            if ((task["status"] == "succeeded" and last["status"] != "succeeded")
                    or (task.get("returncode") is not None and task["returncode"] != last["returncode"])):
                raise WorkflowError("Los intentos no coinciden con el resultado de la tarea")


def with_outcomes(summary: dict[str, Any]) -> dict[str, Any]:
    """Build a diagnostic record from an already verified summary."""
    outcomes = summary.get("task_outcomes", {})
    context = summary.get("timing_context")
    return {**summary, "tasks": [{**task, **({k: v for k, v in outcomes.get(task["name"], {}).items()
                                           if v is not None})} for task in summary["tasks"]],
            **({"task_dependencies": context["dependencies"]} if isinstance(context, dict) else {})}
