"""Workflow parsing, validation and dependency ordering."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .patterns import matches_input, valid_pattern

TASK_FIELDS = frozenset({"argv", "depends_on", "inputs", "input_globs", "input_excludes", "require_input_globs", "outputs", "env", "pass_env", "cache", "timeout", "retries", "retry_delay", "retry_codes", "total_timeout", "resources", "cwd", "python_imports"})


class WorkflowError(ValueError):
    """An invalid workflow or an unsafe workflow path."""

    def __init__(self, message: str, *, code: str = "invalid_workflow",
                 location: str | None = None, line: int | None = None,
                 column: int | None = None, english: str | None = None):
        super().__init__(message)
        self.code = code
        self.location = location
        self.line = line
        self.column = column
        self.english = english

    def diagnostic(self) -> dict[str, Any]:
        result = {"code": self.code, "message": str(self), "location": self.location}
        if self.line is not None:
            result.update(line=self.line, column=self.column)
        return result


def _pointer(*parts: str) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


def _windows_component_valid(component: str) -> bool:
    if (not component or component.endswith((" ", "."))
            or re.search(r'[<>:"|?*\\/\x00-\x1f]', component)):
        return False
    stem = component.split(".", 1)[0].rstrip(" ").upper()
    return not re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", stem)


def _path_key(path: Path) -> str:
    value = str(path)
    if sys.platform in ("darwin", "win32"):
        return unicodedata.normalize("NFC", value).casefold()
    return value


def is_local_path(path: Any) -> bool:
    """Check that a recorded path is safe to display as a project-relative path."""
    return (isinstance(path, str) and 0 < len(path) <= 4096 and "\\" not in path
            and not re.match(r"^[A-Za-z]:", path)
            and all(part not in ("", ".", "..") for part in path.split("/"))
            and not any(unicodedata.category(char).startswith("C") for char in path))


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
    retries: int = 0
    retry_delay: float = 0
    retry_codes: tuple[int, ...] | None = None
    total_timeout: float | None = None
    resources: tuple[str, ...] = ()
    pass_env: tuple[str, ...] = ()
    input_globs: tuple[str, ...] = ()
    input_excludes: tuple[str, ...] = ()
    cwd: str | None = None
    python_imports: str | None = None
    require_input_globs: bool = False


@dataclass(frozen=True)
class Workflow:
    root: Path
    tasks: dict[str, Task]
    source_name: str | None = None
    source_sha256: str | None = None

    def working_directory(self, task: Task) -> Path:
        """Resolve a task's working directory inside the project."""
        return self.path(task.cwd) if task.cwd is not None else self.root

    def path(self, value: str) -> Path:
        """Resolve a declared file without allowing it to leave the project."""
        if not value or "\\" in value:
            raise WorkflowError(f"Ruta de archivo no válida: {value!r}", code="unsafe_path", english=f"Invalid file path: {value!r}")
        relative = Path(value)
        if relative.is_absolute() or any(part in (".", "..") for part in value.split("/")):
            raise WorkflowError(f"La ruta debe ser relativa y sin '..': {value!r}", code="unsafe_path", english=f"Path must be relative and contain no '..': {value!r}")
        if not is_local_path(value):
            raise WorkflowError(f"La ruta debe ser relativa y normalizada: {value!r}", code="unsafe_path",
                                english=f"Path must be a normalized project-relative path: {value!r}")
        if sys.platform == "win32" and any(
            not _windows_component_valid(part) for part in value.split("/")
        ):
            raise WorkflowError(f"Ruta no válida en Windows: {value!r}", code="unsafe_path", english=f"Invalid Windows path: {value!r}")
        if relative.parts[0].casefold() == ".runledger":
            raise WorkflowError(f"La ruta está reservada: {value!r}", code="unsafe_path", english=f"Path is reserved: {value!r}")
        try:
            candidate = self.root / relative
            try:
                resolved = candidate.resolve(strict=True)
            except (FileNotFoundError, NotADirectoryError):
                # Missing outputs and invalid parent directories can be diagnosed
                # by doctor. Strict resolution still detects link loops.
                resolved = candidate.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise WorkflowError(f"No se pudo resolver la ruta: {value!r}", code="unsafe_path", english=f"Could not resolve path: {value!r}") from exc
        if not resolved.is_relative_to(self.root):
            raise WorkflowError(f"La ruta sale del proyecto: {value!r}", code="unsafe_path", english=f"Path resolves outside the project: {value!r}")
        parts = resolved.relative_to(self.root).parts
        if parts and parts[0].casefold() == ".runledger":
            raise WorkflowError(f"La ruta está reservada: {value!r}", code="unsafe_path", english=f"Path is reserved: {value!r}")
        return resolved

    def plan(self, targets: list[str] | None = None) -> list[str]:
        """Return dependencies before their consumers, with stable ordering."""
        requested = list(self.tasks) if not targets else targets
        state: dict[str, int] = {}
        order: list[str] = []
        stack: list[str] = []
        frames = []

        def push(name: str) -> None:
            if name not in self.tasks:
                location = _pointer("tasks", stack[-1], "depends_on") if stack else None
                raise WorkflowError(f"Tarea desconocida: {name}", code="unknown_task", location=location,
                                    english=f"Unknown task: {name}")
            if state.get(name) == 1:
                cycle = stack[stack.index(name):] + [name]
                raise WorkflowError("Dependencia circular: " + " -> ".join(cycle),
                                    code="dependency_cycle", location=_pointer("tasks", name, "depends_on"),
                                    english="Dependency cycle: " + " -> ".join(cycle))
            if state.get(name) == 2:
                return
            state[name] = 1
            stack.append(name)
            frames.append(iter(self.tasks[name].depends_on))

        for target in requested:
            push(target)
            while frames:
                try:
                    dependency = next(frames[-1])
                except StopIteration:
                    name = stack.pop()
                    frames.pop()
                    state[name] = 2
                    order.append(name)
                else:
                    push(dependency)
        return order


def _check_unicode(value: str) -> None:
    if re.search(r"[\ud800-\udfff]", value):
        raise WorkflowError("El flujo contiene caracteres Unicode no válidos", code="invalid_unicode",
                            english="The workflow contains an unpaired Unicode surrogate.")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        _check_unicode(key)
        if key in result:
            raise WorkflowError(f"Clave JSON duplicada: {key}", code="duplicate_key", english=f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _strings(value: Any, label: str, *, location: str, nonempty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item or "\0" in item for item in value
    ):
        raise WorkflowError(f"{label} debe ser una lista de cadenas no vacías", code="invalid_list", location=location)
    if nonempty and not value:
        raise WorkflowError(f"{label} no puede estar vacío", code="empty_list", location=location)
    return tuple(value)


def load_workflow(filename: str | Path) -> Workflow:
    path = Path(filename).resolve()
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise WorkflowError(f"No se pudo leer {path}: {exc}", code="read_error", english=f"Could not read {path}: {exc}") from exc
    return parse_workflow(raw_bytes, path)


def parse_workflow(raw_bytes: bytes, filename: str | Path) -> Workflow:
    """Validate workflow bytes as if stored at the given project path."""
    path = Path(filename).resolve()
    try:
        data = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=_unique_object)
    except json.JSONDecodeError as exc:
        raise WorkflowError(f"JSON no válido: {exc.msg}", code="invalid_json",
                            line=exc.lineno, column=exc.colno, english=f"Invalid JSON: {exc.msg}") from exc
    except UnicodeError as exc:
        raise WorkflowError(f"Codificación no válida en {path}: {exc}", code="invalid_encoding") from exc
    except WorkflowError:
        raise  # Preserve diagnostics raised by the duplicate-key hook.
    except (ValueError, RecursionError) as exc:
        raise WorkflowError(f"JSON no válido: {exc}", code="invalid_json",
                            english=f"Invalid JSON: {exc}") from exc
    pending = [data]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            _check_unicode(value)
        elif isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    if not isinstance(data, dict) or "tasks" not in data or set(data) - {"tasks", "$schema"}:
        raise WorkflowError("El documento debe contener 'tasks' y puede incluir '$schema'",
                            code="invalid_structure", location="")
    if "$schema" in data and (not isinstance(data["$schema"], str) or not data["$schema"]
                              or any(char in data["$schema"] for char in "\0\r\n")):
        raise WorkflowError("$schema debe ser una referencia de esquema no vacía", code="invalid_schema_reference",
                            location="/$schema", english="$schema must be a nonempty schema reference.")
    raw_tasks = data["tasks"]
    if not isinstance(raw_tasks, dict) or not raw_tasks:
        raise WorkflowError("'tasks' debe ser un objeto no vacío", code="invalid_structure", location="/tasks")

    tasks: dict[str, Task] = {}
    task_names: set[str] = set()
    for name, raw in raw_tasks.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise WorkflowError(f"Nombre de tarea no válido: {name!r}", code="invalid_task_name", location=_pointer("tasks", name))
        if sys.platform == "win32" and not _windows_component_valid(name):
            raise WorkflowError(f"Nombre de tarea no válido en Windows: {name!r}",
                                code="invalid_task_name", location=_pointer("tasks", name))
        name_key = name.casefold() if sys.platform in ("darwin", "win32") else name
        if name_key in task_names:
            raise WorkflowError(f"Nombre de tarea duplicado en el sistema de archivos: {name}",
                                code="duplicate_task_name", location=_pointer("tasks", name))
        task_names.add(name_key)
        if not isinstance(raw, dict) or set(raw) - TASK_FIELDS:
            raise WorkflowError(f"Campos no válidos en la tarea {name}", code="invalid_fields", location=_pointer("tasks", name))
        argv = _strings(raw.get("argv"), f"{name}.argv", location=_pointer("tasks", name, "argv"), nonempty=True)
        if argv[0] == "{python}":
            if not sys.executable:
                raise WorkflowError("No se pudo identificar el intérprete de Python", code="missing_python",
                                    location=_pointer("tasks", name, "argv"))
            argv = (sys.executable, *argv[1:])
        cwd = raw.get("cwd")
        if cwd is not None and (not isinstance(cwd, str) or not cwd or "\0" in cwd):
            raise WorkflowError(f"{name}.cwd debe ser una ruta relativa válida", code="invalid_cwd",
                                location=_pointer("tasks", name, "cwd"))
        if cwd == ".":
            cwd = None
        depends = _strings(raw.get("depends_on", []), f"{name}.depends_on", location=_pointer("tasks", name, "depends_on"))
        inputs = _strings(raw.get("inputs", []), f"{name}.inputs", location=_pointer("tasks", name, "inputs"))
        python_imports = raw.get("python_imports")
        if python_imports is not None and (not isinstance(python_imports, str) or python_imports not in inputs):
            raise WorkflowError(f"{name}.python_imports debe ser una entrada explícita", code="invalid_python_imports",
                                location=_pointer("tasks", name, "python_imports"),
                                english=f"{name}.python_imports must be an explicit input path.")
        input_globs = _strings(raw.get("input_globs", []), f"{name}.input_globs", location=_pointer("tasks", name, "input_globs"))
        if len(set(input_globs)) != len(input_globs) or any(not valid_pattern(p) for p in input_globs):
            raise WorkflowError(f"{name}.input_globs debe contener patrones relativos únicos válidos",
                                code="invalid_input_globs", location=_pointer("tasks", name, "input_globs"))
        require_input_globs = raw.get("require_input_globs", False)
        if not isinstance(require_input_globs, bool) or (require_input_globs and not input_globs):
            raise WorkflowError(f"{name}.require_input_globs requiere un booleano y patrones de entrada",
                                code="invalid_require_input_globs", location=_pointer("tasks", name, "require_input_globs"))
        input_excludes = _strings(raw.get("input_excludes", []), f"{name}.input_excludes", location=_pointer("tasks", name, "input_excludes"))
        if (input_excludes and not input_globs or len(set(input_excludes)) != len(input_excludes)
                or any(not valid_pattern(p) for p in input_excludes)):
            raise WorkflowError(f"{name}.input_excludes requiere patrones válidos y input_globs",
                                code="invalid_input_excludes", location=_pointer("tasks", name, "input_excludes"))
        outputs = _strings(raw.get("outputs", []), f"{name}.outputs", location=_pointer("tasks", name, "outputs"))
        resources = _strings(raw.get("resources", []), f"{name}.resources", location=_pointer("tasks", name, "resources"))
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", resource) for resource in resources) or len(set(resources)) != len(resources):
            raise WorkflowError(f"{name}.resources debe contener nombres únicos válidos", code="invalid_resources",
                                location=_pointer("tasks", name, "resources"))
        if any(len(set(items)) != len(items) for items in (depends, inputs, outputs)):
            raise WorkflowError(f"Hay elementos duplicados en la tarea {name}", code="duplicate_item", location=_pointer("tasks", name))
        if set(inputs) & set(outputs):
            raise WorkflowError(f"Una tarea no puede leer y escribir el mismo archivo: {name}", code="input_output_overlap", location=_pointer("tasks", name))
        env = raw.get("env", {})
        if not isinstance(env, dict) or any(
            not isinstance(k, str) or not k or "=" in k or "\0" in k
            or not isinstance(v, str) or "\0" in v
            for k, v in env.items()
        ):
            raise WorkflowError(f"{name}.env debe contener variables de entorno válidas", code="invalid_env", location=_pointer("tasks", name, "env"))
        if sys.platform == "win32" and len({key.upper() for key in env}) != len(env):
            raise WorkflowError(f"{name}.env contiene variables duplicadas en Windows", code="invalid_env",
                                location=_pointer("tasks", name, "env"))
        pass_env = _strings(raw.get("pass_env", []), f"{name}.pass_env", location=_pointer("tasks", name, "pass_env"))
        if (any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in pass_env)
                or len({key.upper() for key in pass_env}) != len(pass_env)
                or {key.upper() for key in pass_env}.intersection(key.upper() for key in env)):
            raise WorkflowError(f"{name}.pass_env debe contener nombres únicos sin solaparse con env",
                                code="invalid_pass_env", location=_pointer("tasks", name, "pass_env"))
        cache = raw.get("cache", False)
        if not isinstance(cache, bool) or (cache and not outputs):
            raise WorkflowError(f"{name}.cache requiere un booleano y archivos de salida", code="invalid_cache", location=_pointer("tasks", name, "cache"))
        timeout = raw.get("timeout")
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not 0 < timeout <= sys.float_info.max
        ):
            raise WorkflowError(f"{name}.timeout debe ser un número positivo finito", code="invalid_timeout", location=_pointer("tasks", name, "timeout"))
        total_timeout = raw.get("total_timeout")
        if total_timeout is not None and (
            isinstance(total_timeout, bool) or not isinstance(total_timeout, (int, float))
            or not 0 < total_timeout <= sys.float_info.max
        ):
            raise WorkflowError(f"{name}.total_timeout debe ser un número positivo finito",
                                code="invalid_total_timeout", location=_pointer("tasks", name, "total_timeout"))
        retries = raw.get("retries", 0)
        if (isinstance(retries, bool) or not isinstance(retries, (int, float))
                or not 0 <= retries <= 10 or int(retries) != retries):
            raise WorkflowError(f"{name}.retries debe ser un entero entre 0 y 10", code="invalid_retries", location=_pointer("tasks", name, "retries"))
        retry_delay = raw.get("retry_delay", 0)
        if (isinstance(retry_delay, bool) or not isinstance(retry_delay, (int, float))
                or not 0 <= retry_delay <= 3600):
            raise WorkflowError(f"{name}.retry_delay debe estar entre 0 y 3600 segundos", code="invalid_retry_delay", location=_pointer("tasks", name, "retry_delay"))
        codes = raw.get("retry_codes")
        if "retry_codes" in raw:
            if (not isinstance(codes, list) or any(
                isinstance(code, bool) or not isinstance(code, (int, float))
                or not -(2 ** 31) <= code < 2 ** 32 or int(code) != code or code == 0
                for code in codes
            ) or len(set(codes)) != len(codes)):
                raise WorkflowError(f"{name}.retry_codes debe contener códigos enteros distintos y no nulos", code="invalid_retry_codes", location=_pointer("tasks", name, "retry_codes"))
            codes = tuple(sorted(int(code) for code in codes))
        tasks[name] = Task(name, argv, depends, inputs, outputs, env, cache, timeout, int(retries), retry_delay, codes, total_timeout, tuple(sorted(resources)), pass_env, input_globs, input_excludes, cwd, python_imports, require_input_globs)

    workflow = Workflow(path.parent, tasks, path.name, hashlib.sha256(raw_bytes).hexdigest())
    owners: dict[str, str] = {}
    output_paths: list[tuple[Path, str, int, str]] = []
    for task in tasks.values():
        if task.cwd is not None:
            try:
                workflow.working_directory(task)
            except WorkflowError as exc:
                exc.location = _pointer("tasks", task.name, "cwd")
                raise
        for field, names in (("inputs", task.inputs), ("outputs", task.outputs)):
            for index, item in enumerate(names):
                try:
                    workflow.path(item)
                except WorkflowError as exc:
                    exc.location = _pointer("tasks", task.name, field, str(index))
                    raise
        for index, item in enumerate(task.outputs):
            output_path = workflow.path(item)
            resolved = _path_key(output_path)
            if resolved in owners:
                raise WorkflowError(f"Salida compartida por {owners[resolved]} y {task.name}: {item}",
                                    code="duplicate_output", location=_pointer("tasks", task.name, "outputs"),
                                    english=f"Output shared by {owners[resolved]} and {task.name}: {item}")
            owners[resolved] = task.name
            output_paths.append((output_path, task.name, index, item))
    for output_path, task_name, index, item in output_paths:
        for parent in output_path.parents:
            owner = owners.get(_path_key(parent))
            if owner is not None:
                raise WorkflowError(
                    f"La salida {item} de {task_name} está dentro de un archivo de salida de {owner}",
                    code="output_path_conflict", location=_pointer("tasks", task_name, "outputs", str(index)),
                    english=f"Output {item} of {task_name} is inside an output file declared by {owner}",
                )
            if parent == workflow.root:
                break
    workflow.plan()
    for task in tasks.values():
        produced_inputs = [(item, owners.get(_path_key(workflow.path(item)))) for item in task.inputs]
        if task.input_globs:
            produced_inputs.extend((output, owner.name) for owner in tasks.values() for output in owner.outputs
                                   if matches_input(task.input_globs, task.input_excludes, output))
        if not any(producer for _, producer in produced_inputs):
            continue
        ancestors = set(workflow.plan(list(task.depends_on))) if task.depends_on else set()
        for item, producer in produced_inputs:
            if producer and producer not in ancestors:
                raise WorkflowError(f"{task.name} debe depender de {producer} para leer {item}",
                                    code="missing_dependency", location=_pointer("tasks", task.name, "inputs"),
                                    english=f"{task.name} must depend on {producer} to read {item}")
    return workflow
