"""Explain recorded task failures and dependency blocking without running commands."""

from __future__ import annotations

import re
from typing import Any

from .attempts import display_attempts
from .model import WorkflowError
from .storage import show_run

_KINDS = {"task_deadline", "timeout", "snapshot_changed", "exit_code", "os_error", "task_error",
          "missing_environment", "unavailable_file"}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def _failure_kind(task: dict[str, Any]) -> str:
    kind = task.get("failure_kind")
    if isinstance(kind, str) and kind in _KINDS:
        return kind
    # Older records may only have an exit code or retry attempt metadata.
    if type(task.get("returncode")) is int and task["returncode"] != 0:
        return "exit_code"
    attempts = display_attempts(task.get("attempts"))
    if attempts and attempts[-1]["status"] == "timeout":
        return "timeout"
    return "unknown"


def diagnose_record(record: dict[str, Any]) -> dict[str, Any]:
    """Return only recorded failure metadata, excluding commands, errors and logs."""
    tasks = record["tasks"]
    names = [task["name"] for task in tasks]
    planned = record.get("planned_tasks")
    has_plan = isinstance(planned, list) and all(isinstance(n, str) for n in planned)
    if not has_plan:
        planned = names
    if (any(not _NAME.fullmatch(n) for n in [*names, *planned])
            or len(set(names)) != len(names) or len(set(planned)) != len(planned)
            or not set(names).issubset(planned)):
        raise WorkflowError("El plan o los nombres de tareas registrados no son válidos")
    by_name = {task["name"]: task for task in tasks}

    def causes(name: str) -> tuple[list[str], bool]:
        # Follow only explicit blocked_by links. A missing link or cycle leaves
        # the explanation incomplete, even if another branch has a known cause.
        found, visiting, finished = set(), set(), set()
        stack = [(name, False)]
        unresolved = False
        while stack:
            current, leaving = stack.pop()
            if leaving:
                visiting.remove(current)
                finished.add(current)
                continue
            if current in visiting:
                unresolved = True
                continue
            if current in finished:
                continue
            task = by_name.get(current)
            if task is None:
                unresolved = True
            elif task["status"] in ("failed", "interrupted"):
                found.add(current)
            elif task["status"] == "skipped":
                blocked = task.get("blocked_by")
                if not isinstance(blocked, list) or not blocked:
                    unresolved = True
                    continue
                visiting.add(current)
                stack.append((current, True))
                for dep in reversed(blocked):
                    if isinstance(dep, str) and _NAME.fullmatch(dep):
                        stack.append((dep, False))
                    else:
                        unresolved = True
            else:
                unresolved = True
        return [n for n in planned if n in found], unresolved

    issues = []
    for name in planned:
        task = by_name.get(name)
        status = task["status"] if task else "not_recorded"
        if status in ("succeeded", "cached", "restored", "resumed"):
            continue
        item = {"name": name, "status": status}
        if status == "failed":
            item["failure_kind"] = _failure_kind(task)
            code = task.get("returncode")
            item["returncode"] = code if type(code) is int and -(2 ** 31) <= code < 2 ** 32 else None
        if status in ("failed", "interrupted", "skipped"):
            item["causes"], item["causes_unresolved"] = causes(name)
        issues.append(item)
    return {"version": 1, "run_id": record["id"], "status": record["status"],
            "plan_recorded": has_plan, "issues": issues}


def diagnose_run(identifier: str, root: str = ".") -> dict[str, Any]:
    return diagnose_record(show_run(identifier, root))


def render_diagnosis(result: dict[str, Any], *, language: str = "es") -> str:
    """Render a diagnosis without including command arguments or console output."""
    if language not in ("es", "en"):
        raise ValueError("Unsupported diagnosis language")
    labels = {
        "title": ("Diagnóstico de Runledger", "Runledger failure diagnosis"),
        "empty": ("Sin incidencias registradas.", "No recorded issues."),
        "name": ("Tarea", "Task"), "status": ("Estado", "Status"),
        "cause": ("Causa", "Cause"), "causes": ("Causas", "Causes"),
        "code": ("Código de salida", "Exit code"), "incomplete": ("Enlaces incompletos", "Incomplete links"),
        "failed": ("Fallida", "Failed"), "interrupted": ("Interrumpida", "Interrupted"),
        "skipped": ("Omitida", "Skipped"), "running": ("En curso", "Running"),
        "not_recorded": ("Sin registro", "Not recorded"),
        "task_deadline": ("Tiempo total agotado", "Total task time limit reached"),
        "timeout": ("Tiempo límite agotado", "Task time limit reached"),
        "snapshot_changed": ("Entradas modificadas", "Inputs changed"),
        "exit_code": ("Comando fallido", "Command failed"),
        "os_error": ("Error del sistema", "System error"), "task_error": ("Error de tarea", "Task error"),
        "missing_environment": ("Entorno ausente", "Missing environment"),
        "unavailable_file": ("Archivo no disponible", "File unavailable"), "unknown": ("Desconocida", "Unknown"),
    }

    def label(key: str) -> str:
        return labels.get(key, labels["unknown"])[language == "en"]

    lines = [f"## {label('title')}", ""]
    if not result["issues"]:
        lines.append(label("empty"))
    else:
        lines.extend([f"| {label('name')} | {label('status')} | {label('cause')} |",
                      "| --- | --- | --- |"])
        for issue in result["issues"]:
            name = issue["name"]
            if not isinstance(name, str) or not _NAME.fullmatch(name):
                raise WorkflowError("Nombre de tarea no válido")
            detail = label(issue.get("failure_kind", "unknown")) if issue["status"] == "failed" else "—"
            if type(issue.get("returncode")) is int:
                detail += f" · {label('code')} {issue['returncode']}"
            if issue["status"] == "skipped":
                causes = issue.get("causes", [])
                if any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in causes):
                    raise WorkflowError("Nombre de tarea no válido")
                detail = f"{label('causes')} " + (", ".join(causes) or "—")
                if issue.get("causes_unresolved"):
                    detail += f" · {label('incomplete')}"
            lines.append(f"| `{name}` | {label(issue['status'])} | {detail} |")
    return "\n".join(lines) + "\n"
