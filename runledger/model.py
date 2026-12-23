"""Workflow parsing, validation and dependency ordering."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class WorkflowError(ValueError):
    """An invalid workflow or an unsafe workflow path."""


@dataclass(frozen=True)
class Task:
    name: str
    argv: tuple[str, ...]
    depends_on: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    env: dict[str, str]
    cache: bool
    timeout: float | None


@dataclass(frozen=True)
class Workflow:
    root: Path
    tasks: dict[str, Task]

    def path(self, value: str) -> Path:
        """Resolve a declared file without allowing it to leave the project."""
        if not value or "\\" in value:
            raise WorkflowError(f"Ruta de archivo no válida: {value!r}")
        relative = Path(value)
        if relative.is_absolute() or any(part in (".", "..") for part in value.split("/")):
            raise WorkflowError(f"La ruta debe ser relativa y sin '..': {value!r}")
        if relative.parts[0] == ".runledger":
            raise WorkflowError(f"La ruta está reservada: {value!r}")
        resolved = (self.root / relative).resolve()
        if not resolved.is_relative_to(self.root):
            raise WorkflowError(f"La ruta sale del proyecto: {value!r}")
        return resolved

    def plan(self, targets: list[str] | None = None) -> list[str]:
        """Return dependencies before their consumers, with stable ordering."""
        requested = list(self.tasks) if not targets else targets
        state: dict[str, int] = {}
        order: list[str] = []
        stack: list[str] = []

        def visit(name: str) -> None:
            if name not in self.tasks:
                raise WorkflowError(f"Tarea desconocida: {name}")
            if state.get(name) == 1:
                cycle = stack[stack.index(name):] + [name]
                raise WorkflowError("Dependencia circular: " + " -> ".join(cycle))
            if state.get(name) == 2:
                return
            state[name] = 1
            stack.append(name)
            for dependency in self.tasks[name].depends_on:
                visit(dependency)
            stack.pop()
            state[name] = 2
            order.append(name)

        for name in requested:
            visit(name)
        return order


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorkflowError(f"Clave JSON duplicada: {key}")
        result[key] = value
    return result


def _strings(value: Any, label: str, *, nonempty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item or "\0" in item for item in value
    ):
        raise WorkflowError(f"{label} debe ser una lista de cadenas no vacías")
    if nonempty and not value:
        raise WorkflowError(f"{label} no puede estar vacío")
    return tuple(value)


def load_workflow(filename: str | Path) -> Workflow:
    path = Path(filename).resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise WorkflowError(f"No se pudo leer {path}: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"tasks"}:
        raise WorkflowError("El documento debe contener únicamente la clave 'tasks'")
    raw_tasks = data["tasks"]
    if not isinstance(raw_tasks, dict) or not raw_tasks:
        raise WorkflowError("'tasks' debe ser un objeto no vacío")

    tasks: dict[str, Task] = {}
    allowed = {"argv", "depends_on", "inputs", "outputs", "env", "cache", "timeout"}
    for name, raw in raw_tasks.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise WorkflowError(f"Nombre de tarea no válido: {name!r}")
        if not isinstance(raw, dict) or set(raw) - allowed:
            raise WorkflowError(f"Campos no válidos en la tarea {name}")
        argv = _strings(raw.get("argv"), f"{name}.argv", nonempty=True)
        depends = _strings(raw.get("depends_on", []), f"{name}.depends_on")
        inputs = _strings(raw.get("inputs", []), f"{name}.inputs")
        outputs = _strings(raw.get("outputs", []), f"{name}.outputs")
        if any(len(set(items)) != len(items) for items in (depends, inputs, outputs)):
            raise WorkflowError(f"Hay elementos duplicados en la tarea {name}")
        if set(inputs) & set(outputs):
            raise WorkflowError(f"Una tarea no puede leer y escribir el mismo archivo: {name}")
        env = raw.get("env", {})
        if not isinstance(env, dict) or any(
            not isinstance(k, str) or not k or "=" in k or "\0" in k
            or not isinstance(v, str) or "\0" in v
            for k, v in env.items()
        ):
            raise WorkflowError(f"{name}.env debe contener variables de entorno válidas")
        cache = raw.get("cache", False)
        if not isinstance(cache, bool) or (cache and not outputs):
            raise WorkflowError(f"{name}.cache requiere un booleano y archivos de salida")
        timeout = raw.get("timeout")
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not 0 < timeout < float("inf")
        ):
            raise WorkflowError(f"{name}.timeout debe ser un número positivo finito")
        tasks[name] = Task(name, argv, depends, inputs, outputs, env, cache, timeout)

    workflow = Workflow(path.parent, tasks)
    owners: dict[Path, str] = {}
    for task in tasks.values():
        for item in task.inputs:
            workflow.path(item)
        for item in task.outputs:
            resolved = workflow.path(item)
            if resolved in owners:
                raise WorkflowError(f"Salida compartida por {owners[resolved]} y {task.name}: {item}")
            owners[resolved] = task.name
    workflow.plan()
    for task in tasks.values():
        ancestors = set(workflow.plan(list(task.depends_on))) if task.depends_on else set()
        for item in task.inputs:
            producer = owners.get(workflow.path(item))
            if producer and producer not in ancestors:
                raise WorkflowError(f"{task.name} debe depender de {producer} para leer {item}")
    return workflow
