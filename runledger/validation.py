"""A read-only validation result for command-line and tool integrations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .model import WorkflowError, load_workflow


_ENGLISH_MESSAGES = {
    "missing_python": "The current Python interpreter could not be identified.",
    "invalid_encoding": "The workflow must be UTF-8 encoded.",
    "invalid_structure": "The document must contain a nonempty 'tasks' object and may include '$schema'.",
    "invalid_task_name": "Use a valid task name beginning with a letter or digit.",
    "invalid_cwd": "The working directory must be a nonempty relative path.",
    "duplicate_task_name": "Task names must be distinct on the current filesystem.",
    "invalid_fields": "A task must be an object containing only supported fields.",
    "invalid_list": "Expected a list of nonempty strings.",
    "empty_list": "The list must contain at least one entry.",
    "invalid_input_globs": "Input globs must be valid, unique relative patterns.",
    "invalid_require_input_globs": "require_input_globs must be a boolean and requires input globs when enabled.",
    "invalid_input_excludes": "Input excludes must be valid, unique patterns and require input globs.",
    "invalid_resources": "Resource names must be valid and unique.",
    "duplicate_item": "Task dependencies, inputs and outputs must each be unique.",
    "input_output_overlap": "A task cannot read and write the same file.",
    "invalid_env": "Environment variables must have valid names and string values.",
    "invalid_pass_env": "Pass-through environment names must be valid, unique and distinct from env.",
    "invalid_cache": "Cache must be a boolean and requires outputs when enabled.",
    "invalid_timeout": "Timeout must be a positive finite number.",
    "invalid_total_timeout": "Total timeout must be a positive finite number.",
    "invalid_retries": "Retries must be an integer between 0 and 10.",
    "invalid_retry_delay": "Retry delay must be between 0 and 3600 seconds.",
    "invalid_retry_codes": "Retry codes must be distinct nonzero integers.",
}


def english_message(exc: WorkflowError) -> str | None:
    """Return a translation when the error has one."""
    return exc.english or _ENGLISH_MESSAGES.get(exc.code)


def workflow_diagnostic(exc: WorkflowError, *, language: str = "es") -> dict[str, Any]:
    """Format a workflow error consistently for validation and execution."""
    if language not in ("es", "en"):
        raise ValueError("Unsupported validation language")
    diagnostic = exc.diagnostic()
    if language == "en":
        diagnostic["message"] = english_message(exc) or "Invalid workflow."
    return diagnostic


def validate_workflow(filename: str | Path, *, language: str = "es") -> dict[str, Any]:
    if language not in ("es", "en"):
        raise ValueError("Unsupported validation language")
    try:
        workflow = load_workflow(filename)
    except WorkflowError as exc:
        return {"valid": False, "diagnostics": [workflow_diagnostic(exc, language=language)]}
    return {"valid": True, "diagnostics": [], "order": workflow.plan()}
