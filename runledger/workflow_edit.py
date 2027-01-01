"""Edit workflow tasks atomically after validating the result."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any

from .model import TASK_FIELDS, Workflow, WorkflowError, parse_workflow
from .scaffold import module_task, script_task


def _read_workflow(filename: str | Path, *, require_writable: bool = True) -> tuple[Path, os.stat_result, bytes, Workflow]:
    """Read a writable regular workflow without following a file link."""
    path = Path(filename).absolute()
    path = path.parent.resolve() / path.name
    try:
        identity = path.lstat()
        if not stat.S_ISREG(identity.st_mode) or identity.st_nlink != 1:
            raise WorkflowError("El flujo debe ser un archivo regular sin enlaces", code="invalid_file",
                                english="The workflow must be a regular file without links.")
        if require_writable and not identity.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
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
    return path, identity, original, parse_workflow(original, path)


def _replace_workflow(path: Path, identity: os.stat_result, original: bytes, document: dict) -> None:
    """Validate and replace the same file that was read."""
    try:
        content = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise WorkflowError("El flujo contiene caracteres Unicode no válidos", code="invalid_unicode",
                            english="The workflow contains an unpaired Unicode surrogate.") from exc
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


def add_script_task(filename: str | Path, name: str, script: str | None = None, *, module: str | None = None,
                    inputs: list[str] | None = None,
                    outputs: list[str] | None = None, args: list[str] | None = None,
                    depends_on: list[str] | None = None, input_globs: list[str] | None = None,
                    input_excludes: list[str] | None = None, pass_env: list[str] | None = None,
                    track_python_imports: bool = True, require_input_globs: bool = False,
                    dry_run: bool = False) -> dict[str, Any]:
    """Append a task and atomically replace the workflow after validation."""
    path, identity, original, workflow = _read_workflow(filename, require_writable=not dry_run)
    if name in workflow.tasks:
        raise WorkflowError(f"La tarea ya existe: {name}", code="duplicate_task_name",
                            english=f"Task already exists: {name}")
    if (script is None) == (module is None):
        raise WorkflowError("Se requiere un script o módulo", code="invalid_module",
                            english="Specify exactly one Python script or module.")
    options = dict(inputs=inputs, outputs=outputs, args=args, input_globs=input_globs,
                   input_excludes=input_excludes, pass_env=pass_env,
                   track_python_imports=track_python_imports, require_input_globs=require_input_globs)
    task = (module_task(path.parent, path, module, **options) if module is not None
            else script_task(path.parent, path, script, **options))
    if depends_on:
        task["depends_on"] = depends_on
    document = json.loads(original)
    document["tasks"][name] = task
    if dry_run:
        parse_workflow(json.dumps(document, ensure_ascii=False).encode("utf-8"), path)
        return {"workflow": str(path), "task": name, "definition": task, "dry_run": True}
    _replace_workflow(path, identity, original, document)
    return {"workflow": str(path), "task": name}


def update_task(filename: str | Path, name: str, *, set_fields: list[str] | None = None,
                unset_fields: list[str] | None = None, lists: dict[str, tuple[list[str], list[str]]] | None = None,
                dry_run: bool = False) -> dict[str, Any]:
    """Update an existing task, validating the entire workflow before saving."""
    path, identity, original, workflow = _read_workflow(filename, require_writable=not dry_run)
    if name not in workflow.tasks:
        raise WorkflowError(f"Tarea desconocida: {name}", code="unknown_task", english=f"Unknown task: {name}")

    def invalid(message: str, english: str) -> WorkflowError:
        return WorkflowError(message, code="invalid_task_update", english=english)

    document = json.loads(original)
    before = document["tasks"][name]
    after = dict(before)
    touched: set[str] = set()

    def claim(field: str) -> None:
        if field not in TASK_FIELDS:
            raise invalid(f"Campo de tarea desconocido: {field}", f"Unknown task field: {field}")
        if field in touched:
            raise invalid(f"Varias operaciones para el campo: {field}", f"Multiple update operations for field: {field}")
        touched.add(field)

    for assignment in set_fields or []:
        field, separator, value = assignment.partition("=")
        if not separator:
            raise invalid("Usa --set FIELD=JSON.", "Use --set FIELD=JSON.")
        claim(field)
        try:
            def reject_constant(value: str) -> None:
                raise ValueError(value)

            def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
                result = dict(pairs)
                if len(result) != len(pairs):
                    raise ValueError("Duplicate JSON key")
                return result

            after[field] = json.loads(value, parse_constant=reject_constant, object_pairs_hook=unique_object)
        except (ValueError, RecursionError) as exc:
            raise invalid(f"JSON no válido para el campo: {field}", f"Invalid JSON for field: {field}") from exc
    for field in unset_fields or []:
        claim(field)
        if field == "argv":
            raise invalid("No se puede quitar el campo obligatorio argv.", "The required argv field cannot be unset.")
        if field not in after:
            raise invalid(f"El campo ya está ausente: {field}", f"Task field is already absent: {field}")
        del after[field]
    for field, (added, removed) in (lists or {}).items():
        if not added and not removed:
            continue
        if field not in {"inputs", "outputs", "depends_on"}:
            raise invalid(f"Lista no admitida: {field}", f"Unsupported list update: {field}")
        claim(field)
        if len(set(added + removed)) != len(added + removed):
            raise invalid(f"Valores repetidos o en conflicto para {field}", f"Repeated or conflicting values for field: {field}")
        values = list(after.get(field, []))
        for value in removed:
            if value not in values:
                raise invalid(f"Valor no encontrado en {field}: {value}", f"Value not found in {field}: {value}")
            values.remove(value)
        for value in added:
            if value in values:
                raise invalid(f"Valor ya presente en {field}: {value}", f"Value already present in {field}: {value}")
            values.append(value)
        after[field] = values
    if not touched:
        raise invalid("Indica al menos una modificación.", "Specify at least one task update.")

    document["tasks"][name] = after
    changed = sorted(field for field in touched if (field in before) != (field in after)
                     or json.dumps(before.get(field), sort_keys=True) != json.dumps(after.get(field), sort_keys=True))
    if dry_run:
        parse_workflow(json.dumps(document, ensure_ascii=True).encode("utf-8"), path)
    elif changed:
        _replace_workflow(path, identity, original, document)

    def display_value(field: str, value: Any) -> Any:
        if field == "env" and isinstance(value, dict):
            return {key: "<redacted>" for key in value}
        return value

    changes = {field: {"before": display_value(field, before.get(field)),
                       "after": display_value(field, after.get(field))} for field in changed}
    return {"workflow": str(path), "task": name, "changes": changes, "dry_run": dry_run}


def remove_task(filename: str | Path, name: str, *, cascade: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """Remove task definitions, optionally including their dependents. Never delete files."""
    path, identity, original, workflow = _read_workflow(filename, require_writable=not dry_run)
    if name not in workflow.tasks:
        raise WorkflowError(f"Tarea desconocida: {name}", code="unknown_task", english=f"Unknown task: {name}")
    direct = sorted(task.name for task in workflow.tasks.values() if name in task.depends_on)
    if direct and not cascade:
        raise WorkflowError("Otras tareas dependen de esta tarea: " + ", ".join(direct), code="task_has_dependents",
                            english="Other tasks depend on this task: " + ", ".join(direct) + ". Use --cascade to remove them too.")
    selected = {name}
    order = workflow.plan()
    if cascade:
        for candidate in order:
            if any(dep in selected for dep in workflow.tasks[candidate].depends_on):
                selected.add(candidate)
    if len(selected) == len(workflow.tasks):
        raise WorkflowError("El flujo debe conservar al menos una tarea", code="empty_tasks",
                            english="The workflow must retain at least one task.")
    removed = [task for task in reversed(order) if task in selected]
    document = json.loads(original)
    for task in removed:
        del document["tasks"][task]
    if dry_run:
        parse_workflow(json.dumps(document, ensure_ascii=False).encode("utf-8"), path)
    else:
        _replace_workflow(path, identity, original, document)
    return {"workflow": str(path), "tasks": removed, "dry_run": dry_run}


def rename_task(filename: str | Path, name: str, new_name: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Rename a task and update its direct dependency references."""
    path, identity, original, workflow = _read_workflow(filename, require_writable=not dry_run)
    if name not in workflow.tasks:
        raise WorkflowError(f"Tarea desconocida: {name}", code="unknown_task", english=f"Unknown task: {name}")
    if new_name in workflow.tasks:
        raise WorkflowError(f"La tarea ya existe: {new_name}", code="duplicate_task_name",
                            english=f"Task already exists: {new_name}")
    document = json.loads(original)
    document["tasks"] = {new_name if key == name else key: value for key, value in document["tasks"].items()}
    updated = []
    for task_name, task in document["tasks"].items():
        if name in task.get("depends_on", []):
            task["depends_on"] = [new_name if dep == name else dep for dep in task["depends_on"]]
            updated.append(task_name)
    if dry_run:
        parse_workflow(json.dumps(document, ensure_ascii=False).encode("utf-8"), path)
    else:
        _replace_workflow(path, identity, original, document)
    return {"workflow": str(path), "name": name, "new_name": new_name, "updated_dependents": updated,
            "dry_run": dry_run}
