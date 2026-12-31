"""Create a GitHub Actions workflow for an existing Runledger project."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .model import WorkflowError, load_workflow


ACTION_REF = "jjlmoya/runledger@52eedb4e0a948d6a15e1b450221a8c28f8f212c7"  # v0.6.0
DESTINATION = Path(".github/workflows/runledger.yml")


def initialize_github_actions(filename: str | Path, *, root: str | Path = ".",
                              targets: list[str] | None = None, jobs: int = 1) -> dict[str, Any]:
    """Write a new Actions file in the repository root without replacing existing files."""
    root = Path(root).resolve()
    source = (root / filename).resolve()
    try:
        relative = source.relative_to(root).as_posix()
    except ValueError as exc:
        raise WorkflowError("El flujo debe estar dentro del repositorio", code="unsafe_path",
                            english="The workflow must be inside the repository.") from exc
    if "${{" in relative or any(ord(char) < 32 for char in relative):
        raise WorkflowError("Ruta de flujo no válida", code="unsafe_path", english="Invalid workflow path.")
    if type(jobs) is not int or jobs < 1:
        raise WorkflowError("jobs debe ser positivo", code="invalid_jobs", english="jobs must be positive.")
    workflow = load_workflow(source)
    plan = workflow.plan(targets)
    required_env = sorted({key for name in plan for key in workflow.tasks[name].pass_env})
    destination = root / DESTINATION
    for path in (root / ".github", root / ".github/workflows", destination):
        if path.is_symlink():
            raise WorkflowError("No se permiten enlaces en la ruta de CI", code="unsafe_path",
                                english="Symlinks are not allowed in the CI path.")
    if destination.exists():
        raise WorkflowError(f"Ya existe {DESTINATION.as_posix()}", code="workflow_exists",
                            english=f"{DESTINATION.as_posix()} already exists.")
    lines = ["name: Runledger", "on: [push, pull_request]", "permissions:", "  contents: read", "jobs:",
             "  workflow:", "    runs-on: ubuntu-latest", "    steps:", "      - uses: actions/checkout@v7",
             "        with:", "          persist-credentials: false", "      - uses: actions/setup-python@v7",
             "        with:", "          python-version: '3.11'",
             "      # Install your script's dependencies here if needed.", f"      - uses: {ACTION_REF}",
             "        id: ledger", "        with:", f"          workflow: {json.dumps(relative)}"]
    if targets:
        lines.append(f"          targets: {json.dumps(' '.join(targets))}")
    lines.append(f"          jobs: '{jobs}'")
    content = "\n".join(lines) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    identity = None
    try:
        with destination.open("x", encoding="utf-8", newline="\n") as stream:
            identity = os.fstat(stream.fileno())
            stream.write(content)
    except FileExistsError as exc:
        raise WorkflowError(f"Ya existe {DESTINATION.as_posix()}", code="workflow_exists",
                            english=f"{DESTINATION.as_posix()} already exists.") from exc
    except OSError:
        if identity is not None:
            try:
                if os.path.samestat(destination.lstat(), identity):
                    destination.unlink()
            except FileNotFoundError:
                pass
        raise
    return {"file": DESTINATION.as_posix(), "workflow": relative, "targets": targets or [],
            "required_env": required_env, "action": ACTION_REF}
