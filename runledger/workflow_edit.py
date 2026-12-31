"""Add script tasks to an existing workflow after validating the result."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any

from .model import WorkflowError, parse_workflow
from .scaffold import script_task


def add_script_task(filename: str | Path, name: str, script: str, *, inputs: list[str] | None = None,
                    outputs: list[str] | None = None, args: list[str] | None = None,
                    depends_on: list[str] | None = None, input_globs: list[str] | None = None,
                    input_excludes: list[str] | None = None, pass_env: list[str] | None = None,
                    track_python_imports: bool = True, require_input_globs: bool = False) -> dict[str, Any]:
    """Append a task and atomically replace the workflow after validation."""
    path = Path(filename).absolute()
    path = path.parent.resolve() / path.name
    try:
        identity = path.lstat()
        if not stat.S_ISREG(identity.st_mode) or identity.st_nlink != 1:
            raise WorkflowError("El flujo debe ser un archivo regular sin enlaces", code="invalid_file",
                                english="The workflow must be a regular file without links.")
        if not identity.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            raise WorkflowError("El flujo es de solo lectura", code="read_only",
                                english="The workflow is read-only.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not os.path.samestat(identity, os.fstat(stream.fileno())):
                raise WorkflowError("El flujo cambió durante la lectura", code="file_changed",
                                    english="The workflow changed while it was being read.")
            original = stream.read()
    except FileNotFoundError as exc:
        raise WorkflowError(f"No se encuentra el flujo: {path}", code="read_error",
                            english=f"Workflow not found: {path}") from exc
    workflow = parse_workflow(original, path)
    if name in workflow.tasks:
        raise WorkflowError(f"La tarea ya existe: {name}", code="duplicate_task_name",
                            english=f"Task already exists: {name}")
    task = script_task(path.parent, path, script, inputs=inputs, outputs=outputs, args=args,
                       input_globs=input_globs, input_excludes=input_excludes, pass_env=pass_env,
                       track_python_imports=track_python_imports, require_input_globs=require_input_globs)
    if depends_on:
        task["depends_on"] = depends_on
    document = json.loads(original)
    document["tasks"][name] = task
    content = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    parse_workflow(content, path)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary_path, stat.S_IMODE(identity.st_mode))
        current = path.lstat()
        if not os.path.samestat(identity, current) or not stat.S_ISREG(current.st_mode) or path.read_bytes() != original:
            raise WorkflowError("El flujo cambió antes de guardarlo", code="file_changed",
                                english="The workflow changed before it could be saved.")
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return {"workflow": str(path), "task": name}
