"""Analyze recorded task durations and the dependency critical path."""

from __future__ import annotations

import math
import re
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from .graph import valid_recorded_graph
from .model import WorkflowError
from .pins import list_pins
from .storage import history, show_run


def _seconds(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _wall_seconds(record: dict[str, Any]) -> float | None:
    # Recovery time is not the time at which the abandoned process stopped.
    if record.get("recovery") == {"reason": "abandoned_run"}:
        return None
    try:
        start = datetime.fromisoformat(record["started_at"])
        end = datetime.fromisoformat(record["finished_at"])
        return _seconds((end - start).total_seconds())
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _execution_conditions(record: dict[str, Any]) -> dict[str, Any] | None:
    jobs, options = record.get("jobs"), record.get("options")
    if (type(jobs) is not int or jobs < 1 or not isinstance(options, dict)
            or any(type(options.get(key)) is not bool for key in ("use_cache", "restore", "keep_going"))
            or "resume" not in options or (options["resume"] is not None and not isinstance(options["resume"], str))):
        return None
    force = options.get("force", [])
    if (not isinstance(force, list) or any(not isinstance(name, str) or not name for name in force)
            or len(set(force)) != len(force)):
        return None
    timeout = options.get("run_timeout")
    if "run_timeout" in options and (_seconds(timeout) is None or timeout <= 0):
        return None
    return {"jobs": jobs, **{key: options[key] for key in ("use_cache", "restore", "keep_going")},
            "resume": options["resume"] is not None, **({"force": sorted(force)} if force else {}),
            **({"run_timeout": timeout} if timeout is not None else {})}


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
    invalid_outcomes = []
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
        if name in by_name and task.get("status") not in ("succeeded", "cached", "restored", "resumed"):
            invalid_outcomes.append(name)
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
    complete = record.get("status") == "succeeded" and valid_order and not missing and not invalid_outcomes and bool(rows)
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
    workflow = record.get("workflow")
    workflow_file = workflow.get("file") if isinstance(workflow, dict) else None
    if not isinstance(workflow_file, str) or not workflow_file or any(c in workflow_file for c in "/\\\0\r\n"):
        workflow_file = None
    return {
        "run_id": record["id"], "complete": complete, "wall_seconds": _wall_seconds(record),
        "workflow_file": workflow_file,
        "execution_conditions": _execution_conditions(record),
        "task_seconds": round(sum(row["seconds"] or 0 for row in rows), 6),
        "critical_path": path, "critical_path_seconds": duration, "missing": missing,
        "invalid_outcomes": invalid_outcomes,
        "valid_dependencies": valid_order and all(row["depends_on"] is not None for row in rows), "tasks": rows,
    }


def _delta(before: float | None, after: float | None) -> float | None:
    return round(after - before, 6) if before is not None and after is not None else None


def compare_timing(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare measured durations by task name, preserving missing values."""
    old = {task["name"]: task for task in before["tasks"]}
    new = {task["name"]: task for task in after["tasks"]}
    tasks = []
    for name in dict.fromkeys([*new, *old]):
        first, second = old.get(name, {}), new.get(name, {})
        tasks.append({
            "name": name, "before_status": first.get("status"), "after_status": second.get("status"),
            "before_seconds": first.get("seconds"), "after_seconds": second.get("seconds"),
            "delta_seconds": _delta(first.get("seconds"), second.get("seconds")),
        })
    return {
        "baseline_id": before["run_id"], "baseline_complete": before["complete"],
        "wall_delta_seconds": _delta(before["wall_seconds"], after["wall_seconds"]),
        "task_delta_seconds": _delta(before["task_seconds"], after["task_seconds"])
        if before["complete"] and after["complete"] else None,
        "critical_path_delta_seconds": _delta(before["critical_path_seconds"], after["critical_path_seconds"]),
        "tasks": tasks,
    }


def _comparability_reason(before: dict[str, Any], after: dict[str, Any]) -> str | None:
    if not before["complete"] or not after["complete"]:
        return "incomplete_measurements"
    if not before.get("workflow_file") or not after.get("workflow_file"):
        return "missing_workflow_identity"
    if before["workflow_file"] != after["workflow_file"]:
        return "different_workflows"
    if {task["name"] for task in before["tasks"]} != {task["name"] for task in after["tasks"]}:
        return "different_tasks"
    elif {task["name"]: set(task["depends_on"]) for task in before["tasks"]} != {
        task["name"]: set(task["depends_on"]) for task in after["tasks"]
    }:
        return "different_dependencies"
    elif before.get("execution_conditions") is None or after.get("execution_conditions") is None:
        return "missing_execution_conditions"
    elif before["execution_conditions"] != after["execution_conditions"]:
        return "different_execution_conditions"
    elif {task["name"]: task["status"] for task in before["tasks"]} != {
        task["name"]: task["status"] for task in after["tasks"]
    }:
        return "different_task_outcomes"
    return None


def wall_time_budget(before: dict[str, Any], after: dict[str, Any], limit: float) -> dict[str, Any]:
    """Evaluate an absolute wall-time regression budget for comparable runs."""
    if _seconds(limit) is None:
        raise WorkflowError("El límite de regresión debe ser un número finito no negativo")
    delta = _delta(before["wall_seconds"], after["wall_seconds"])
    reason = "incomplete_measurements" if delta is None else _comparability_reason(before, after)
    status = "unavailable" if reason else "regressed" if delta > limit else "within_budget"
    return {"status": status, "max_regression_seconds": limit, "delta_seconds": delta, "reason": reason}


def task_time_budget(before: dict[str, Any], after: dict[str, Any], limit: float) -> dict[str, Any]:
    """Check each task's duration against an absolute regression limit."""
    if _seconds(limit) is None:
        raise WorkflowError("El límite de regresión debe ser un número finito no negativo")
    reason = _comparability_reason(before, after)
    tasks = []
    if reason is None:
        previous = {task["name"]: task["seconds"] for task in before["tasks"]}
        for task in after["tasks"]:
            delta = _delta(previous[task["name"]], task["seconds"])
            if delta is None:
                reason = "incomplete_measurements"
                tasks = []
                break
            tasks.append({"name": task["name"], "delta_seconds": delta, "regressed": delta > limit})
    status = "unavailable" if reason else "regressed" if any(task["regressed"] for task in tasks) else "within_budget"
    return {"status": status, "max_regression_seconds": limit, "reason": reason, "tasks": tasks}


def budget_exit_code(*budgets: dict[str, Any]) -> int:
    """Return the most restrictive result when several budgets are requested."""
    return max(({"within_budget": 0, "regressed": 1, "unavailable": 2}[b["status"]] for b in budgets), default=0)


def _record_time(record: dict[str, Any]) -> datetime | None:
    try:
        value = datetime.fromisoformat(record["started_at"])
        return value if value.utcoffset() is not None else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _pinned_baseline(record: dict[str, Any], timing: dict[str, Any], root: str | Path, *,
                     require_wall: bool = False) -> dict[str, Any] | None:
    """Select the newest earlier pinned run with comparable measurements."""
    current_time = _record_time(record)
    if current_time is None or not timing["complete"] or (require_wall and timing["wall_seconds"] is None):
        return None
    candidates = []
    for identifier in list_pins(root):
        if identifier == record["id"]:
            continue
        candidate = show_run(identifier, root)
        started = _record_time(candidate)
        if started is None or started >= current_time or candidate["status"] != "succeeded":
            continue
        measured = analyze_timing(candidate)
        if require_wall and measured["wall_seconds"] is None:
            continue
        if _comparability_reason(measured, timing) is None:
            candidates.append((started, identifier, measured))
    return max(candidates, key=lambda item: (item[0], item[1]))[2] if candidates else None


def _historical_baseline(record: dict[str, Any], timing: dict[str, Any], root: str | Path,
                         limit: int, minimum: int) -> tuple[dict[str, Any] | None, list[str]]:
    """Build a median from earlier comparable runs of the latest matching definition."""
    current_time = _record_time(record)
    if current_time is None or not timing["complete"]:
        return None, []
    candidates = []
    for candidate in history(root):
        started = _record_time(candidate)
        if started is None or started >= current_time or candidate["status"] != "succeeded":
            continue
        workflow = candidate.get("workflow")
        sha = workflow.get("sha256") if isinstance(workflow, dict) else None
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            continue
        try:
            measured = analyze_timing(candidate)
        except WorkflowError:
            continue
        if measured["wall_seconds"] is not None and _comparability_reason(measured, timing) is None:
            candidates.append((started, candidate["id"], sha, measured))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if not candidates:
        return None, []
    definition = candidates[0][2]
    samples = [item for item in candidates if item[2] == definition][:limit]
    identifiers = [item[1] for item in samples]
    if len(samples) < minimum:
        return None, identifiers
    timings = [item[3] for item in samples]
    aggregate = dict(timings[0], run_id=None, critical_path=None)
    for field in ("wall_seconds", "task_seconds", "critical_path_seconds"):
        aggregate[field] = round(median(item[field] for item in timings), 6)
    task_times = [{task["name"]: task["seconds"] for task in item["tasks"]} for item in timings]
    aggregate["tasks"] = [dict(task, seconds=round(median(row[task["name"]] for row in task_times), 6))
                          for task in timings[0]["tasks"]]
    return aggregate, identifiers


def run_timing(identifier: str, root: str | Path = ".", *, baseline: str | None = None,
               baseline_pinned: bool = False,
               baseline_history: int | None = None, min_samples: int | None = None,
               max_regression_seconds: float | None = None,
               max_task_regression_seconds: float | None = None) -> dict[str, Any]:
    if sum((baseline is not None, baseline_pinned, baseline_history is not None)) > 1:
        raise WorkflowError("Elige una sola referencia explícita, fijada o histórica")
    if baseline_history is not None and (type(baseline_history) is not int or baseline_history < 1):
        raise WorkflowError("El número de muestras debe ser un entero positivo")
    if min_samples is not None and (baseline_history is None or type(min_samples) is not int
                                    or min_samples < 1 or min_samples > baseline_history):
        raise WorkflowError("El mínimo de muestras debe estar entre 1 y el límite histórico")
    minimum = min(3, baseline_history) if baseline_history is not None and min_samples is None else min_samples
    for limit in (max_regression_seconds, max_task_regression_seconds):
        if limit is not None and _seconds(limit) is None:
            raise WorkflowError("El límite de regresión debe ser un número finito no negativo")
    if ((max_regression_seconds is not None or max_task_regression_seconds is not None)
            and baseline is None and not baseline_pinned and baseline_history is None):
        raise WorkflowError("El límite de regresión requiere una ejecución de referencia")
    record = show_run(identifier, root)
    result = analyze_timing(record)
    before = analyze_timing(show_run(baseline, root)) if baseline is not None else None
    if baseline_pinned:
        before = _pinned_baseline(record, result, root, require_wall=max_regression_seconds is not None)
        result["baseline_selection"] = {"status": "selected" if before else "unavailable",
                                        "id": before["run_id"] if before else None,
                                        "reason": None if before else "no_comparable_pinned_run"}
    if baseline_history is not None:
        before, identifiers = _historical_baseline(record, result, root, baseline_history, minimum)
        result["baseline_selection"] = {"mode": "history", "status": "selected" if before else "unavailable",
                                        "id": None, "statistic": "median", "run_ids": identifiers,
                                        "limit": baseline_history, "minimum_samples": minimum,
                                        "reason": None if before else "insufficient_comparable_history"}
    if (baseline_pinned or baseline_history is not None) and before is None:
        reason = result["baseline_selection"]["reason"]
        if max_regression_seconds is not None:
            result["budget"] = {"status": "unavailable", "max_regression_seconds": max_regression_seconds,
                                "delta_seconds": None, "reason": reason}
        if max_task_regression_seconds is not None:
            result["task_budget"] = {"status": "unavailable", "max_regression_seconds": max_task_regression_seconds,
                                     "reason": reason, "tasks": []}
        return result
    if before is not None:
        result["comparison"] = compare_timing(before, result)
        if max_regression_seconds is not None:
            result["budget"] = wall_time_budget(before, result, max_regression_seconds)
        if max_task_regression_seconds is not None:
            result["task_budget"] = task_time_budget(before, result, max_task_regression_seconds)
    return result
