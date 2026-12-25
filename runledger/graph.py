"""Export selected workflow dependencies in Graphviz DOT format."""

from __future__ import annotations

import json

from .model import Workflow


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
