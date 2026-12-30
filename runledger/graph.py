"""Export selected workflow dependencies as Graphviz or Mermaid graphs."""

from __future__ import annotations

import json
import re
from typing import Any

from .model import Workflow

RUN_STATUS_LABELS = {
    "succeeded": ("Correcta", "Succeeded"), "cached": ("En caché", "Cached"),
    "restored": ("Restaurada", "Restored"), "resumed": ("Reanudada", "Resumed"),
    "failed": ("Fallida", "Failed"), "skipped": ("Omitida", "Skipped"),
    "interrupted": ("Interrumpida", "Interrupted"), "running": ("En curso", "Running"),
    "not_run": ("Sin ejecutar", "Not run"),
}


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


def render_mermaid(workflow: Workflow, targets: list[str] | None = None) -> str:
    """Render a GitHub-compatible flowchart without exposing task commands."""
    order = workflow.plan(targets)
    # Generated IDs avoid Mermaid keywords such as `end` and `subgraph`.
    identifiers = {name: f"n{index}" for index, name in enumerate(order)}
    lines = ["flowchart LR"]
    for name in order:
        resources = workflow.tasks[name].resources
        label = name + ("<br/>Resources: " + ", ".join(resources) if resources else "")
        lines.append(f'  {identifiers[name]}["{label}"]')
    for name in order:
        for dependency in workflow.tasks[name].depends_on:
            lines.append(f"  {identifiers[dependency]} --> {identifiers[name]}")
    return "\n".join([*lines, ""])


def recorded_run_graph(record: dict[str, Any]) -> tuple[list[str], dict[str, list[str]], dict[str, str]] | None:
    """Validate the recorded graph and return task statuses, including unstarted tasks."""
    order, graph, tasks = record.get("planned_tasks"), record.get("task_dependencies"), record.get("tasks")
    if (not valid_recorded_graph(order, graph) or not order
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) for name in order)
            or not isinstance(tasks, list) or any(not isinstance(task, dict) or not isinstance(task.get("name"), str)
                                                for task in tasks)):
        return None
    by_name = {task["name"]: task.get("status") for task in tasks}
    if (len(by_name) != len(tasks) or not set(by_name) <= set(order)
            or any(not isinstance(status, str) or status not in RUN_STATUS_LABELS or status == "not_run" for status in by_name.values())
            or (record.get("status") == "succeeded" and (set(by_name) != set(order)
                or any(status not in ("succeeded", "cached", "restored", "resumed") for status in by_name.values())))):
        return None
    return order, graph, {name: by_name.get(name, "not_run") for name in order}


def render_run_mermaid(record: dict[str, Any], *, language: str = "es") -> str | None:
    """Render recorded task outcomes, or return None for an incomplete graph."""
    data = recorded_run_graph(record)
    if data is None or language not in ("es", "en"):
        return None
    order, graph, by_name = data
    # Timing imports graph validation, so defer this import until rendering.
    from .timing import analyze_timing

    try:
        critical = analyze_timing(record).get("critical_path") or []
    except (KeyError, TypeError, ValueError):
        critical = []
    critical_nodes = set(critical)
    critical_edges = set(zip(critical, critical[1:]))
    critical_links = []
    identifiers = {name: f"n{index}" for index, name in enumerate(order)}
    lines = ["flowchart LR"]
    for name in order:
        status = by_name[name]
        label = RUN_STATUS_LABELS[status][1 if language == "en" else 0]
        lines.append(f'  {identifiers[name]}["{name}<br/>{label}"]')
    link_index = 0
    for name in order:
        for dependency in graph[name]:
            if (dependency, name) in critical_edges:
                critical_links.append(link_index)
            lines.append(f"  {identifiers[dependency]} --> {identifiers[name]}")
            link_index += 1
    colors = {"success": "#d1fae5", "failure": "#fee2e2", "pending": "#e5e7eb", "active": "#dbeafe"}
    for style, color in colors.items():
        lines.append(f"  classDef {style} fill:{color},stroke:#475569,color:#111827;")
    for name in order:
        status = by_name.get(name, "not_run")
        style = ("success" if status in ("succeeded", "cached", "restored", "resumed") else
                 "failure" if status in ("failed", "interrupted") else "active" if status == "running" else "pending")
        lines.append(f"  class {identifiers[name]} {style};")
    if critical_nodes:
        lines.append("  classDef critical stroke:#ad7100,stroke-width:3px;")
        lines.append(f"  class {','.join(identifiers[name] for name in critical)} critical;")
        if critical_links:
            lines.append(f"  linkStyle {','.join(map(str, critical_links))} stroke:#ad7100,stroke-width:3px;")
    return "\n".join([*lines, ""])
