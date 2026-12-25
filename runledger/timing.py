"""Analyze recorded task durations and the dependency critical path."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any

from .graph import valid_recorded_graph
from .model import WorkflowError
from .storage import show_run


def _seconds(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _wall_seconds(record: dict[str, Any]) -> float | None:
    try:
        start = datetime.fromisoformat(record["started_at"])
        end = datetime.fromisoformat(record["finished_at"])
        return _seconds((end - start).total_seconds())
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def analyze_timing(record: dict[str, Any]) -> dict[str, Any]:
    """Use recorded durations to calculate the longest dependency chain."""
    if record.get("status") == "running":
        raise WorkflowError("Espera a que termine la ejecución")
    tasks = record["tasks"]
    by_name = {task["name"]: task for task in tasks}
    order = record.get("planned_tasks", list(by_name))
    if not isinstance(order, list) or any(not isinstance(name, str) for name in order):
        raise WorkflowError("La lista de tareas planificadas no es válida")
    graph = record.get("task_dependencies")
    rows = []
    missing = []
    for name in order:
        task = by_name.get(name, {})
        elapsed = _seconds(task.get("elapsed_seconds"))
        if isinstance(graph, dict):
            deps = graph.get(name)
        else:
            provenance = task.get("provenance")
            deps = list(provenance["dependencies"]) if (
                isinstance(provenance, dict) and isinstance(provenance.get("dependencies"), dict)
            ) else task.get("depends_on")
        if not isinstance(deps, list) or any(not isinstance(dep, str) for dep in deps):
            deps = None
        if elapsed is None or deps is None:
            missing.append(name)
        rows.append({"name": name, "status": task.get("status"), "seconds": elapsed, "depends_on": deps})

    positions = {name: index for index, name in enumerate(order)}
    valid_order = (len(positions) == len(order) and len(by_name) == len(tasks) and set(by_name) <= set(order)
                   and ("task_dependencies" not in record or valid_recorded_graph(order, graph)))
    if valid_order and isinstance(graph, dict):
        for name, task in by_name.items():
            provenance = task.get("provenance")
            dependencies = provenance.get("dependencies") if isinstance(provenance, dict) else None
            if isinstance(dependencies, dict) and set(dependencies) != set(graph[name]):
                valid_order = False
                break
    if valid_order:
        for row in rows:
            if row["depends_on"] is not None and any(
                dep not in positions or positions[dep] >= positions[row["name"]] for dep in row["depends_on"]
            ):
                valid_order = False
                break
    complete = record.get("status") == "succeeded" and valid_order and not missing and bool(rows)
    path, duration = None, None
    if complete:
        totals: dict[str, float] = {}
        previous: dict[str, str | None] = {}
        for row in rows:
            deps = row["depends_on"]
            parent = max(deps, key=totals.__getitem__) if deps else None
            previous[row["name"]] = parent
            totals[row["name"]] = row["seconds"] + (totals[parent] if parent is not None else 0)
        parents = {dep for row in rows for dep in row["depends_on"]}
        last = max((name for name in totals if name not in parents), key=totals.__getitem__)
        duration = round(totals[last], 6)
        path = []
        while last is not None:
            path.append(last)
            last = previous[last]
        path.reverse()
    return {
        "run_id": record["id"], "complete": complete, "wall_seconds": _wall_seconds(record),
        "task_seconds": round(sum(row["seconds"] or 0 for row in rows), 6),
        "critical_path": path, "critical_path_seconds": duration, "missing": missing,
        "valid_dependencies": valid_order and all(row["depends_on"] is not None for row in rows), "tasks": rows,
    }


def run_timing(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    return analyze_timing(show_run(identifier, root))
