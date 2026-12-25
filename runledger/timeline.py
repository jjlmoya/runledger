"""Summarize task overlap from the recorded lifecycle journal."""

from __future__ import annotations

import heapq
from datetime import datetime
from pathlib import Path
from typing import Any

from .events import run_journal, validate_journal
from .model import WorkflowError
from .storage import show_run


def analyze_timeline(events: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    """Measure event intervals, preserving unfinished tasks as unknown."""
    if record.get("recovery") in ({"reason": "abandoned_run"}, {"reason": "unsealed_run"}):
        raise WorkflowError("La recuperación no dispone de tiempos de cierre fiables para la línea temporal")
    validate_journal(events, record)
    stamps = [datetime.fromisoformat(event["timestamp"]) for event in events]
    if any(after < before for before, after in zip(stamps, stamps[1:])):
        raise WorkflowError("Las fechas del historial no son cronológicas")
    start = stamps[0]
    offset = lambda stamp: round((stamp - start).total_seconds(), 6)
    rows = {}
    active = set()
    peak = 0
    busy = 0.0
    last = start
    for event, stamp in zip(events[1:-1], stamps[1:-1]):
        if active:
            busy += (stamp - last).total_seconds()
        last = stamp
        name = event["task"]
        if event["event"] == "task_started":
            rows[name] = {"name": name, "start_seconds": offset(stamp), "end_seconds": None,
                          "status": None}
            active.add(name)
            peak = max(peak, len(active))
        else:
            row = rows.setdefault(name, {"name": name, "start_seconds": None, "end_seconds": None, "status": None})
            row.update(status=event["status"], end_seconds=offset(stamp) if name in active else None)
            active.discard(name)
    complete = not active
    wall = offset(stamps[-1])
    return {"run_id": record["id"], "status": record["status"], "complete": complete,
            "wall_seconds": wall, "peak_tasks": peak if complete else None,
            "busy_seconds": round(busy, 6) if complete else None,
            "idle_seconds": round(max(0, wall - busy), 6) if complete else None,
            "tasks": list(rows.values())}


def run_timeline(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    record = show_run(identifier, root)
    return analyze_timeline(run_journal(record["id"], root), record)


def timeline_trace(result: dict[str, Any]) -> dict[str, Any]:
    """Convert complete task intervals to Chrome Trace Event Format."""
    if not result["complete"]:
        raise WorkflowError("La línea temporal incompleta no se puede exportar como traza")
    intervals = []
    for task in result["tasks"]:
        start, end = task["start_seconds"], task["end_seconds"]
        if start is None or end is None:
            continue
        intervals.append((round(start * 1_000_000), round(end * 1_000_000), task))
    intervals.sort(key=lambda item: item[0])
    busy: list[tuple[int, int]] = []
    available: list[int] = []
    lanes = 0
    events = [{"ph": "M", "name": "process_name", "pid": 1, "tid": 0,
               "args": {"name": "Runledger " + result["run_id"]}}]
    for start, end, task in intervals:
        while busy and busy[0][0] <= start:
            _, lane = heapq.heappop(busy)
            heapq.heappush(available, lane)
        if available:
            lane = heapq.heappop(available)
        else:
            lanes += 1
            lane = lanes
            events.append({"ph": "M", "name": "thread_name", "pid": 1, "tid": lane,
                           "args": {"name": f"Task lane {lane}"}})
        heapq.heappush(busy, (end, lane))
        events.append({"ph": "X", "cat": "task", "name": task["name"], "pid": 1, "tid": lane,
                       "ts": start, "dur": end - start, "args": {"status": task["status"]}})
    return {"traceEvents": events, "displayTimeUnit": "ms"}


def render_timeline(result: dict[str, Any], *, width: int = 40) -> str:
    """Draw event intervals on a shared time scale for terminal output."""
    if width < 1:
        raise ValueError("width must be positive")
    wall = result["wall_seconds"]
    names = max((len(task["name"]) for task in result["tasks"]), default=0)
    lines = [f"{result['run_id']}  {result['status']}  {wall:g}s"]
    for task in result["tasks"]:
        start, end = task["start_seconds"], task["end_seconds"]
        bar = [" "] * width
        if start is not None:
            left = min(width - 1, int(start / wall * width)) if wall else 0
            right = min(width, max(left + 1, round(end / wall * width))) if end is not None and wall else left + 1
            bar[left:right] = ["#" if end is not None else "?"] * (right - left)
        span = f"{start:g}–{end:g}s" if start is not None and end is not None else "—"
        lines.append(f"  {task['name']:<{names}} |{''.join(bar)}| {span}  {task['status'] or '—'}")
    if result["complete"]:
        lines.append(f"Pico {result['peak_tasks']} tareas | ocupado {result['busy_seconds']:g}s | "
                     f"inactivo {result['idle_seconds']:g}s")
    else:
        lines.append("Historial de tareas incompleto")
    return "\n".join(lines) + "\n"
