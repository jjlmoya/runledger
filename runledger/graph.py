"""Export selected workflow dependencies in Graphviz DOT format."""

from __future__ import annotations

import json
from typing import Any

from .model import Workflow


def valid_recorded_graph(order: Any, graph: Any) -> bool:
    """Check that a recorded graph matches its topological task order."""
    if (not isinstance(order, list) or any(not isinstance(name, str) for name in order)
            or not isinstance(graph, dict) or len(set(order)) != len(order) or set(graph) != set(order)):
        return False
    seen = set()
    for name in order:
        deps = graph[name]
        if (not isinstance(deps, list) or any(not isinstance(dep, str) for dep in deps)
                or len(set(deps)) != len(deps) or not set(deps) <= seen):
            return False
        seen.add(name)
    return True


def render_dot(workflow: Workflow, targets: list[str] | None = None) -> str:
    """Render a read-only graph without exposing commands or environment values."""
    order = workflow.plan(targets)
    lines = ["digraph runledger {", "  rankdir=LR;"]
    for name in order:
        resources = workflow.tasks[name].resources
        label = name + ("\nResources: " + ", ".join(resources) if resources else "")
        lines.append(f"  {json.dumps(name)} [label={json.dumps(label)}];")
    for name in order:
        for dependency in workflow.tasks[name].depends_on:
            lines.append(f"  {json.dumps(dependency)} -> {json.dumps(name)};")
    return "\n".join([*lines, "}", ""])
