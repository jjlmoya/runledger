"""Inspect a cache entry and explain whether its outputs can be reused."""

from __future__ import annotations

import json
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
    try:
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
    ):
        return CacheDecision("invalid_entry")

    missing, changed, unreadable = [], [], []
    for name in task.outputs:
        try:
            output = workflow.path(name)
            if not output.is_file():
                missing.append(name)
            elif digest_file(output) != record["outputs"][name]:
                changed.append(name)
        except (OSError, WorkflowError):
            unreadable.append(name)
    if unreadable:
        return CacheDecision("unreadable_outputs", tuple(unreadable))
    if missing:
        return CacheDecision("missing_outputs", tuple(missing))
    if changed:
        return CacheDecision("changed_outputs", tuple(changed))
    return CacheDecision("hit", record=record)
