"""Find tasks potentially affected by declared file changes without executing them."""

from __future__ import annotations

from typing import Any

from .model import Workflow, _path_key


def analyze_impact(workflow: Workflow, paths: list[str],
                   targets: list[str] | None = None) -> dict[str, Any]:
    """Follow declared dependencies from changed inputs and outputs in plan order."""
    changed: dict[str, str] = {}
    for path in paths:
        changed.setdefault(_path_key(workflow.path(path)), path)
    matched: set[str] = set()
    affected: set[str] = set()
    results = []
    for name in workflow.plan(targets):
        task = workflow.tasks[name]
        inputs = [path for path in task.inputs if _path_key(workflow.path(path)) in changed]
        outputs = [path for path in task.outputs if _path_key(workflow.path(path)) in changed]
        dependencies = [dep for dep in task.depends_on if dep in affected]
        if not (inputs or outputs or dependencies):
            continue
        affected.add(name)
        matched.update(_path_key(workflow.path(path)) for path in inputs + outputs)
        results.append({"name": name, "inputs": inputs, "outputs": outputs, "dependencies": dependencies})
    return {"paths": list(changed.values()),
            "unmatched": [path for key, path in changed.items() if key not in matched],
            "tasks": results}
