"""Inspect a cache entry and explain whether its outputs can be reused."""

from __future__ import annotations

import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from .fingerprint import digest_file
from .model import Task, Workflow, WorkflowError
from .storage import storage_path, valid_record


def validate_forced_tasks(order: list[str], names: list[str] | None, *, use_cache: bool) -> frozenset[str]:
    """Reject forced tasks outside the selected plan before creating run state."""
    forced = frozenset(names or [])
    if forced and not use_cache:
        raise WorkflowError("No se puede combinar --force con --no-cache")
    unknown = forced.difference(order)
    if unknown:
        raise WorkflowError("Tareas fuera del plan seleccionado: " + ", ".join(sorted(unknown)))
    return forced


@dataclass(frozen=True)
class CacheDecision:
    reason: str
    paths: tuple[str, ...] = ()
    record: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {"reason": self.reason, "paths": list(self.paths)}


class OriginRecords:
    """Read each origin once per workflow operation, including parallel tasks."""

    def __init__(self, root: Path):
        self.root = root
        self._records: dict[str, dict[str, dict[str, Any]] | None] = {}
        self._lock = Lock()

    def _read(self, run_id: str) -> dict[str, dict[str, Any]] | None:
        try:
            directory = storage_path(self.root) / "runs" / run_id
            path = directory / "record.json"
            if directory.is_symlink() or path.is_symlink() or not path.is_file():
                return None
            record = json.loads(path.read_text(encoding="utf-8"))
            if not valid_record(record, run_id) or record["status"] == "running":
                return None
            tasks = {item["name"]: {key: item.get(key) for key in
                     ("status", "fingerprint", "outputs", "output_modes")} for item in record["tasks"]}
            return tasks if len(tasks) == len(record["tasks"]) else None
        except (OSError, ValueError, UnicodeError):
            return None

    def matches(self, task: Task, fingerprint: str, entry: dict[str, Any]) -> bool:
        run_id = entry.get("run_id")
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            return False
        with self._lock:
            if run_id not in self._records:
                self._records[run_id] = self._read(run_id)
            record = self._records[run_id]
        origin = record.get(task.name) if record is not None else None
        return (origin is not None and origin["status"] == "succeeded"
                and origin["fingerprint"] == fingerprint and origin["outputs"] == entry["outputs"]
                and (entry.get("modes") is None or origin["output_modes"] == entry["modes"]))


def inspect_entry(path: Path, workflow: Workflow, task: Task, *, fingerprint: str | None = None,
                  origins: OriginRecords | None = None) -> CacheDecision:
    if path.is_symlink():
        return CacheDecision("invalid_entry")
    try:
        if not path.exists():
            return CacheDecision("missing_entry")
        if not path.is_file():
            return CacheDecision("invalid_entry")
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return CacheDecision("missing_entry")
    except (ValueError, UnicodeError):
        return CacheDecision("invalid_entry")
    except OSError:
        return CacheDecision("unreadable_entry")

    if (
        not isinstance(record, dict)
        or not isinstance(record.get("outputs"), dict)
        or set(record["outputs"]) != set(task.outputs)
        or not isinstance(record.get("run_id"), str)
        or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
               for value in record["outputs"].values())
    ):
        return CacheDecision("invalid_entry")

    modes = record.get("modes")
    if modes is not None and (
        not isinstance(modes, dict) or set(modes) != set(task.outputs)
        or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())
    ):
        return CacheDecision("invalid_entry")
    if fingerprint is not None and not (origins or OriginRecords(workflow.root)).matches(task, fingerprint, record):
        return CacheDecision("invalid_entry")

    missing, changed, unreadable = [], [], []
    for name in task.outputs:
        try:
            output = workflow.path(name)
            if not output.is_file():
                missing.append(name)
            elif (digest_file(output) != record["outputs"][name]
                  or (modes is not None and stat.S_IMODE(output.stat().st_mode) & 0o777 != modes[name])):
                changed.append(name)
        except (OSError, WorkflowError):
            unreadable.append(name)
    if unreadable:
        return CacheDecision("unreadable_outputs", tuple(unreadable))
    if missing:
        return CacheDecision("missing_outputs", tuple(missing), record)
    if changed:
        return CacheDecision("changed_outputs", tuple(changed), record)
    return CacheDecision("hit", record=record)
