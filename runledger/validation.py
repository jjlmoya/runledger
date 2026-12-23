"""A read-only validation result for command-line and tool integrations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .model import WorkflowError, load_workflow


def validate_workflow(filename: str | Path) -> dict[str, Any]:
    try:
        workflow = load_workflow(filename)
    except WorkflowError as exc:
        return {"valid": False, "diagnostics": [exc.diagnostic()]}
    return {"valid": True, "diagnostics": [], "order": workflow.plan()}
