"""Inspect a cache entry and explain whether its outputs can be reused."""

from __future__ import annotations

import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .fingerprint import digest_file
from .model import Task, Workflow, WorkflowError
from .storage import storage_path, valid_record


@dataclass(frozen=True)
class CacheDecision:
    reason: str
    paths: tuple[str, ...] = ()
    record: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {"reason": self.reason, "paths": list(self.paths)}


def _origin_matches(workflow: Workflow, task: Task, fingerprint: str, entry: dict[str, Any]) -> bool:
    run_id = entry.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return False
    try:
        directory = storage_path(workflow.root) / "runs" / run_id
        record_path = directory / "record.json"
        if directory.is_symlink() or record_path.is_symlink() or not record_path.is_file():
            return False
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if not valid_record(record, run_id) or record["status"] == "running":
            return False
        matches = [item for item in record["tasks"] if item["name"] == task.name]
        return (len(matches) == 1 and matches[0]["status"] == "succeeded"
                and matches[0].get("fingerprint") == fingerprint
                and matches[0]["outputs"] == entry["outputs"]
                and (entry.get("modes") is None or matches[0].get("output_modes") == entry["modes"]))
    except (OSError, ValueError, UnicodeError):
        return False


def inspect_entry(path: Path, workflow: Workflow, task: Task, *, fingerprint: str | None = None) -> CacheDecision:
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
    if fingerprint is not None and not _origin_matches(workflow, task, fingerprint, record):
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
