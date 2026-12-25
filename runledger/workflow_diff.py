"""Compare workflow definitions without exposing command or environment values."""

from __future__ import annotations

from dataclasses import fields
from typing import Any

from .model import Task, Workflow

_FIELDS = tuple(field.name for field in fields(Task) if field.name != "name")


def _affected(workflow: Workflow, changed: set[str]) -> list[str]:
    affected: set[str] = set()
    order = workflow.plan()
    for name in order:
        if name in changed or any(dep in affected for dep in workflow.tasks[name].depends_on):
            affected.add(name)
    return [name for name in order if name in affected]


def compare_workflows(before: Workflow, after: Workflow) -> dict[str, Any]:
    """Report changed task fields and downstream impact in both definitions."""
    changes = []
    for name in sorted(before.tasks.keys() | after.tasks.keys()):
        old, new = before.tasks.get(name), after.tasks.get(name)
        if old is None or new is None:
            changes.append({"name": name, "change": "added" if old is None else "removed", "fields": []})
        else:
            fields = [field for field in _FIELDS if getattr(old, field) != getattr(new, field)]
            if fields:
                changes.append({"name": name, "change": "changed", "fields": fields})
    changed = {item["name"] for item in changes}
    before_plan, after_plan = before.plan(), after.plan()
    return {"before_sha256": before.source_sha256, "after_sha256": after.source_sha256,
            "tasks": changes, "plan_before": before_plan, "plan_after": after_plan,
            "plan_changed": before_plan != after_plan, "changed": bool(changes) or before_plan != after_plan,
            "affected_before": _affected(before, changed), "affected_after": _affected(after, changed)}
