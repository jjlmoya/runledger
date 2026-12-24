"""Versioned, output-free lifecycle events for workflow consumers."""

from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .model import WorkflowError
from .storage import now, show_run, storage_path

EventSink = Callable[[dict[str, Any]], None]


def make_event(kind: str, run_id: str | None, **fields: Any) -> dict[str, Any]:
    return {"schema_version": 1, "event": kind, "run_id": run_id, "timestamp": now(), **fields}


def append_event(path: Path, event: dict[str, Any]) -> None:
    if path.is_symlink():
        raise OSError("El historial de eventos no puede ser un enlace")
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "ab") as stream:
        stream.write((json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))


def _valid_event(event: Any, run_id: str) -> bool:
    if not isinstance(event, dict) or type(event.get("schema_version")) is not int or event["schema_version"] != 1:
        return False
    if event.get("run_id") != run_id or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return False
    try:
        stamp = datetime.fromisoformat(event["timestamp"])
        if stamp.utcoffset() is None or stamp.utcoffset().total_seconds() != 0:
            return False
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    common = {"schema_version", "event", "run_id", "timestamp"}
    name = lambda value: isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value) is not None
    kind = event.get("event")
    if kind == "run_started":
        tasks = event.get("tasks")
        return (set(event) == common | {"jobs", "tasks"} and type(event.get("jobs")) is int and event["jobs"] > 0
                and isinstance(tasks, list) and bool(tasks) and all(name(t) for t in tasks)
                and len(tasks) == len(set(tasks)))
    if kind == "task_started":
        return set(event) == common | {"task"} and name(event.get("task"))
    if kind == "task_finished":
        elapsed, code = event.get("elapsed_seconds"), event.get("returncode")
        return (set(event) == common | {"task", "status", "elapsed_seconds", "returncode"} and name(event.get("task"))
                and event.get("status") in ("succeeded", "cached", "restored", "resumed", "failed", "interrupted", "skipped")
                and (elapsed is None or (type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0))
                and (code is None or type(code) is int))
    if kind == "run_finished":
        return set(event) == common | {"status"} and event.get("status") in ("succeeded", "failed", "interrupted")
    return False


def read_journal(path: Path, record: dict[str, Any]) -> list[dict[str, Any]]:
    """Read and validate a completed journal against its run record."""
    if path.is_symlink() or not path.is_file():
        raise WorkflowError("El historial de eventos falta o no es un archivo regular")
    try:
        with path.open(encoding="utf-8") as source:
            events = [json.loads(line) for line in source]
    except (OSError, UnicodeError, ValueError, OverflowError) as exc:
        raise WorkflowError("No se pudo leer el historial de eventos") from exc
    return validate_journal(events, record)


def validate_journal(events: list[dict[str, Any]], record: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate a decoded journal against a run record, including offline copies."""
    try:
        valid = bool(events) and all(_valid_event(event, record["id"]) for event in events)
    except OverflowError:
        valid = False
    if not valid:
        raise WorkflowError("El historial contiene eventos no válidos")
    if (events[0]["event"] != "run_started" or events[-1]["event"] != "run_finished"
            or events[0]["jobs"] != record.get("jobs") or events[0]["tasks"] != record.get("planned_tasks")
            or events[-1]["status"] != record["status"]):
        raise WorkflowError("El historial de eventos no coincide con la ejecución")
    planned = set(events[0]["tasks"])
    recorded = {task["name"]: task for task in record["tasks"]}
    started, finished = set(), {}
    for event in events[1:-1]:
        kind, task = event["event"], event.get("task")
        if task not in planned or task in finished:
            raise WorkflowError("La secuencia de eventos de tareas no es válida")
        if kind == "task_started" and task not in started:
            started.add(task)
        elif kind == "task_finished" and ((task in started) != (event["status"] == "skipped")):
            finished[task] = event
        else:
            raise WorkflowError("La secuencia de eventos de tareas no es válida")
    if (len(recorded) != len(record["tasks"]) or not set(recorded).issubset(planned)
            or any(t not in recorded or any(recorded[t].get(field) != event[field]
                   for field in ("status", "elapsed_seconds", "returncode")) for t, event in finished.items())
            or not started.issubset(recorded)
            or (record["status"] != "interrupted" and not started.issubset(finished))
            or (record["status"] != "interrupted" and set(recorded) != set(finished))
            or (record["status"] == "succeeded" and set(finished) != planned)):
        raise WorkflowError("Los eventos de tareas no coinciden con la ejecución")
    return events


def run_journal(identifier: str, root: str | Path = ".") -> list[dict[str, Any]]:
    record = show_run(identifier, root)
    if record["status"] == "running":
        raise WorkflowError("La ejecución sigue en curso")
    if record.get("events_file") != "events.jsonl":
        raise WorkflowError("Esta ejecución no tiene un historial de eventos")
    path = storage_path(Path(root)) / "runs" / record["id"] / "events.jsonl"
    return read_journal(path, record)
