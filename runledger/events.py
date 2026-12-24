"""Versioned, output-free lifecycle events for workflow consumers."""

from __future__ import annotations

from typing import Any, Callable

from .storage import now

EventSink = Callable[[dict[str, Any]], None]


def make_event(kind: str, run_id: str | None, **fields: Any) -> dict[str, Any]:
    return {"schema_version": 1, "event": kind, "run_id": run_id, "timestamp": now(), **fields}
