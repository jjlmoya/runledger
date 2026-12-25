"""Build a read-only, resource-aware schedule for a workflow."""

from __future__ import annotations

import heapq
from typing import Any

from .model import Workflow, WorkflowError
from .timing import analyze_timing


def plan_schedule(workflow: Workflow, targets: list[str] | None = None, *, jobs: int = 1) -> dict[str, Any]:
    """Group tasks into feasible waves, assuming each wave finishes before the next."""
    if type(jobs) is not int or jobs < 1:
        raise WorkflowError("jobs debe ser un entero positivo")
    order = workflow.plan(targets)
    position = {name: index for index, name in enumerate(order)}
    remaining = {name: len(workflow.tasks[name].depends_on) for name in order}
    dependents: dict[str, list[str]] = {name: [] for name in order}
    for name in order:
        for dependency in workflow.tasks[name].depends_on:
            dependents[dependency].append(name)
    ready = [position[name] for name in order if not remaining[name]]
    heapq.heapify(ready)
    waves = []
    while ready:
        selected = []
        deferred = []
        resources: set[str] = set()
        while ready and len(selected) < jobs:
            index = heapq.heappop(ready)
            name = order[index]
            required = workflow.tasks[name].resources
            if resources.intersection(required):
                deferred.append(index)
                continue
            selected.append(name)
            resources.update(required)
        for index in deferred:
            heapq.heappush(ready, index)
        waves.append({"tasks": selected, "resources": sorted(resources)})
        for name in selected:
            for dependent in dependents[name]:
                remaining[dependent] -= 1
                if not remaining[dependent]:
                    heapq.heappush(ready, position[dependent])
    return {"jobs": jobs, "task_count": len(order), "waves": waves}


def estimate_schedule(workflow: Workflow, record: dict[str, Any], targets: list[str] | None = None,
                      *, jobs: int = 1) -> dict[str, Any]:
    """Simulate the worker pool using fresh task durations from a matching run."""
    if type(jobs) is not int or jobs < 1:
        raise WorkflowError("jobs debe ser un entero positivo")
    order = workflow.plan(targets)
    result: dict[str, Any] = {"baseline_id": record["id"], "jobs": jobs, "status": "unavailable",
                              "estimated_seconds": None, "tasks": []}
    source = record.get("workflow")
    if (not workflow.source_sha256 or not isinstance(source, dict)
            or source.get("sha256") != workflow.source_sha256 or source.get("file") != workflow.source_name):
        return {**result, "reason": "different_workflow"}
    if record.get("status") != "succeeded":
        return {**result, "reason": "incomplete_measurements"}
    timing = analyze_timing(record)
    if not timing["complete"]:
        return {**result, "reason": "incomplete_measurements"}
    measured = {task["name"]: task for task in timing["tasks"]}
    if any(name not in measured or measured[name]["status"] != "succeeded" for name in order):
        return {**result, "reason": "missing_fresh_tasks"}
    if any(set(measured[name]["depends_on"]) != set(workflow.tasks[name].depends_on) for name in order):
        return {**result, "reason": "different_dependencies"}

    # Compute the dependency-only bound and exclusive-resource workloads.
    longest: dict[str, float] = {}
    previous: dict[str, str | None] = {}
    resources: dict[str, float] = {}
    for name in order:
        task = workflow.tasks[name]
        parent = max(task.depends_on, key=longest.__getitem__, default=None)
        previous[name] = parent
        longest[name] = measured[name]["seconds"] + (longest[parent] if parent else 0)
        for resource in task.resources:
            resources[resource] = resources.get(resource, 0) + measured[name]["seconds"]
    serial = sum(measured[name]["seconds"] for name in order)
    parents = {dep for name in order for dep in workflow.tasks[name].depends_on}
    last = max((name for name in order if name not in parents), key=longest.__getitem__)
    critical_seconds = longest[last]
    critical_path = []
    while last is not None:
        critical_path.append(last)
        last = previous[last]
    critical_path.reverse()

    # Keep only dependency-ready tasks in workflow order. Resource conflicts
    # return to the queue until a running task releases its resources.
    position = {name: index for index, name in enumerate(order)}
    remaining = {name: len(workflow.tasks[name].depends_on) for name in order}
    dependents: dict[str, list[str]] = {name: [] for name in order}
    for name in order:
        for parent in workflow.tasks[name].depends_on:
            dependents[parent].append(name)
    ready = [position[name] for name in order if not remaining[name]]
    heapq.heapify(ready)
    held: set[str] = set()
    running: list[tuple[float, int, str]] = []
    rows = []
    now = 0.0
    while ready or running:
        deferred = []
        while ready and len(running) < jobs:
            index = heapq.heappop(ready)
            name = order[index]
            task = workflow.tasks[name]
            if held.intersection(task.resources):
                deferred.append(index)
                continue
            held.update(task.resources)
            end = now + measured[name]["seconds"]
            heapq.heappush(running, (end, index, name))
            rows.append({"name": name, "start_seconds": round(now, 6), "finish_seconds": round(end, 6)})
        for index in deferred:
            heapq.heappush(ready, index)
        if not running:
            raise WorkflowError("No se pudo completar la planificación")
        now = running[0][0]
        while running and running[0][0] == now:
            _, _, name = heapq.heappop(running)
            held.difference_update(workflow.tasks[name].resources)
            for child in dependents[name]:
                remaining[child] -= 1
                if not remaining[child]:
                    heapq.heappush(ready, position[child])
    if len(rows) != len(order):
        raise WorkflowError("No se pudo completar la planificación")
    return {**result, "status": "estimated", "reason": None, "estimated_seconds": round(now, 6), "tasks": rows,
            "serial_seconds": round(serial, 6), "speedup": round(serial / now, 6) if now > 0 else None,
            "critical_path_seconds": round(critical_seconds, 6), "critical_path": critical_path,
            "resource_seconds": {name: round(seconds, 6) for name, seconds in sorted(resources.items())}}


def estimate_scaling(workflow: Workflow, record: dict[str, Any], targets: list[str] | None = None,
                     *, max_jobs: int) -> dict[str, Any]:
    """Compare the same baseline across worker counts without executing tasks."""
    if type(max_jobs) is not int or not 1 <= max_jobs <= 64:
        raise WorkflowError("El máximo de trabajadores debe ser un entero entre 1 y 64")
    points = []
    for jobs in range(1, max_jobs + 1):
        estimate = estimate_schedule(workflow, record, targets, jobs=jobs)
        if estimate["status"] != "estimated":
            return {"baseline_id": record["id"], "status": "unavailable",
                    "reason": estimate["reason"], "points": []}
        if jobs == 1:
            summary = {"baseline_id": record["id"], "status": "estimated", "reason": None,
                       "serial_seconds": estimate["serial_seconds"],
                       "critical_path_seconds": estimate["critical_path_seconds"],
                       "resource_seconds": estimate["resource_seconds"]}
        previous = points[-1]["estimated_seconds"] if points else None
        seconds = estimate["estimated_seconds"]
        points.append({"jobs": jobs, "estimated_seconds": seconds, "speedup": estimate["speedup"],
                       "saved_seconds": round(previous - seconds, 6) if previous is not None else None})
    return {**summary, "points": points}
