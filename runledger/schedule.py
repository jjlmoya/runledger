"""Build a read-only, resource-aware schedule for a workflow."""

from __future__ import annotations

import heapq
from typing import Any

from .model import Workflow, WorkflowError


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
