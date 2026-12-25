"""Inspect a workflow's local prerequisites without running commands."""

from __future__ import annotations

import os
from typing import Any

from .executable import resolve_executable
from .fingerprint import task_environment
from .model import Workflow, WorkflowError
from .patterns import expand_patterns, matches_input


def inspect_prerequisites(workflow: Workflow, targets: list[str] | None = None) -> dict[str, Any]:
    """Check executables and file paths for the selected tasks and their dependencies."""
    order = workflow.plan(targets)
    producers = {
        workflow.path(path): name
        for name in order for path in workflow.tasks[name].outputs
    }
    tasks, issues = [], []
    for name in order:
        task = workflow.tasks[name]
        entry: dict[str, Any] = {"name": name, "executable": None, "inputs": [], "outputs": []}
        tasks.append(entry)

        def issue(code: str, path: str | None = None, *, variable: str | None = None) -> None:
            item = {"task": name, "code": code}
            if path is not None:
                item["path"] = path
            if variable is not None:
                item["variable"] = variable
            issues.append(item)

        for key in task.pass_env:
            if key not in os.environ:
                issue("environment_missing", variable=key)
        try:
            executable = resolve_executable(workflow.root, task.argv[0], task_environment(task, require_all=False))
            if executable is None:
                issue("executable_missing")
            else:
                entry["executable"] = str(executable)
        except (OSError, WorkflowError):
            issue("executable_unavailable")

        declared_inputs = list(task.inputs)
        if task.input_globs:
            try:
                declared_inputs.extend(expand_patterns(workflow, task.input_globs, task.input_excludes))
            except (OSError, WorkflowError):
                issue("input_glob_unavailable")
            declared_inputs.extend(path for owner in order for path in workflow.tasks[owner].outputs
                                   if matches_input(task.input_globs, task.input_excludes, path))
        for declared in dict.fromkeys(declared_inputs):
            path = workflow.path(declared)
            producer = producers.get(path)
            item = {"path": declared, "status": "present" if path.is_file() else "missing"}
            if producer is not None:
                item["producer"] = producer
            if not path.is_file():
                if path.exists():
                    item["status"] = "not_file"
                    issue("input_not_file", declared)
                elif producer is not None:
                    item["status"] = "generated"
                else:
                    issue("input_missing", declared)
            entry["inputs"].append(item)

        for declared in task.outputs:
            path = workflow.path(declared)
            parent = path.parent
            while not parent.exists() and parent != workflow.root:
                parent = parent.parent
            if path.exists() and not path.is_file():
                status = "not_file"
                issue("output_not_file", declared)
            elif not parent.is_dir():
                status = "invalid_parent"
                issue("output_parent_not_directory", declared)
            else:
                status = "present" if path.is_file() else "creatable"
            entry["outputs"].append({"path": declared, "status": status})
    return {"status": "issues" if issues else "ready", "tasks": tasks, "issues": issues}
