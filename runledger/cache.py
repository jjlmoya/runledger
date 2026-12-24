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


@dataclass(frozen=True)
class CacheDecision:
    reason: str
    paths: tuple[str, ...] = ()
    record: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {"reason": self.reason, "paths": list(self.paths)}


def inspect_entry(path: Path, workflow: Workflow, task: Task) -> CacheDecision:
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
