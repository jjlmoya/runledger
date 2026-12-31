"""Inspect a workflow's local prerequisites without running commands."""

from __future__ import annotations

import os
from typing import Any

from .executable import executable_path_keys, resolve_executable
from .fingerprint import task_environment
from .model import Workflow, WorkflowError, _path_key
from .patterns import expand_patterns, matches_input, unmatched_patterns
from .python_inputs import local_python_inputs, python_search_roots


_HINTS = {
    "environment_missing": ("Set the required variable in the process environment or secret manager.",
                            "Define la variable requerida en el entorno o gestor de secretos."),
    "executable_missing": ("Install the executable or correct argv[0] and the task's PATH.",
                           "Instala el ejecutable o corrige argv[0] y el PATH de la tarea."),
    "executable_unavailable": ("Check executable permissions and the task's executable path.",
                               "Comprueba los permisos y la ruta del ejecutable."),
    "input_glob_unavailable": ("Check input glob paths and permissions inside the project.",
                               "Comprueba las rutas y permisos de los patrones de entrada."),
    "input_glob_empty": ("Check the pattern and exclusions, or confirm that files will arrive before running.",
                         "Comprueba el patrón y las exclusiones, o confirma que llegarán archivos antes de ejecutar."),
    "python_imports_unavailable": ("Check the Python source and its local imports for syntax or access errors.",
                                   "Comprueba la sintaxis y los permisos del código Python local."),
    "input_not_file": ("Point the input to a file, or correct the existing directory.",
                       "Indica un archivo como entrada o corrige el directorio existente."),
    "input_missing": ("Create the input file or declare a dependency on its producer.",
                      "Crea el archivo de entrada o declara una dependencia de su productor."),
    "output_not_file": ("Choose an output path that is not an existing directory.",
                        "Elige una ruta de salida que no sea un directorio existente."),
    "output_parent_not_directory": ("Choose an output path whose existing parents are directories.",
                                    "Elige una ruta cuyos directorios superiores sean válidos."),
    "working_directory_missing": ("Create the task's working directory before running it.",
                                  "Crea el directorio de trabajo antes de ejecutar la tarea."),
    "working_directory_not_directory": ("Point cwd to a directory inside the project.",
                                       "Indica un directorio del proyecto en cwd."),
}


def inspect_prerequisites(workflow: Workflow, targets: list[str] | None = None, *,
                          hints: bool = False, language: str = "es") -> dict[str, Any]:
    """Check executables and file paths for the selected tasks and their dependencies."""
    if language not in ("en", "es"):
        raise ValueError("Unsupported hint language")
    order = workflow.plan(targets)
    producers = {
        workflow.path(path): name
        for name in order for path in workflow.tasks[name].outputs
    }
    tasks, issues, warnings = [], [], []
    for name in order:
        task = workflow.tasks[name]
        entry: dict[str, Any] = {"name": name, "executable": None, "inputs": [], "outputs": []}
        tasks.append(entry)
        ancestors = set(workflow.plan(list(task.depends_on))) if task.depends_on else set()
        generated = {path: producer for path, producer in producers.items() if producer in ancestors}

        def issue(code: str, path: str | None = None, *, variable: str | None = None) -> None:
            item = {"task": name, "code": code}
            if path is not None:
                item["path"] = path
            if variable is not None:
                item["variable"] = variable
            if hints:
                item["hint"] = _HINTS[code][0 if language == "en" else 1]
            issues.append(item)

        for key in task.pass_env:
            if key not in os.environ:
                issue("environment_missing", variable=key)
        cwd = workflow.working_directory(task)
        if not cwd.is_dir():
            creators = sorted({producer for path, producer in generated.items() if cwd in path.parents})
            if not cwd.exists() and creators:
                entry["working_directory"] = {"status": "generated", "producers": creators}
            else:
                issue("working_directory_not_directory" if cwd.exists() else "working_directory_missing", task.cwd)
        try:
            env = task_environment(task, require_all=False)
            executable = resolve_executable(cwd, task.argv[0], env)
            if executable is None:
                candidates = executable_path_keys(cwd, task.argv[0], env) if generated else set()
                creators = sorted({producer for path, producer in generated.items()
                                   if _path_key(path) in candidates})
                if creators:
                    entry["executable_producers"] = creators
                else:
                    issue("executable_missing")
            else:
                entry["executable"] = str(executable)
        except (OSError, WorkflowError):
            issue("executable_unavailable")

        declared_inputs = list(task.inputs)
        if task.python_imports:
            try:
                declared_inputs.extend(local_python_inputs(workflow, task.python_imports, roots=python_search_roots(workflow, task)))
            except (OSError, WorkflowError):
                issue("python_imports_unavailable", task.python_imports)
        if task.input_globs:
            try:
                matched = set(expand_patterns(workflow, task.input_globs, task.input_excludes))
                matched.update(path for owner in order for path in workflow.tasks[owner].outputs
                               if matches_input(task.input_globs, task.input_excludes, path))
                declared_inputs.extend(sorted(matched))
                for pattern in unmatched_patterns(task.input_globs, matched):
                    if task.require_input_globs:
                        issue("input_glob_empty", pattern)
                    else:
                        warning = {"task": name, "code": "input_glob_empty", "path": pattern}
                        if hints:
                            warning["hint"] = _HINTS["input_glob_empty"][0 if language == "en" else 1]
                        warnings.append(warning)
            except (OSError, WorkflowError):
                issue("input_glob_unavailable")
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
    return {"status": "issues" if issues else "ready", "tasks": tasks, "issues": issues, "warnings": warnings}


def readiness_summary(workflow: Workflow) -> dict[str, Any]:
    """Return dashboard-safe diagnostics with hints in both supported languages."""
    result = inspect_prerequisites(workflow)
    def localized(items: list[dict]) -> list[dict]:
        return [{**item, "hints": {"en": _HINTS[item["code"]][0], "es": _HINTS[item["code"]][1]}} for item in items]

    return {"status": result["status"], "task_count": len(result["tasks"]),
            "issues": localized(result["issues"]), "warnings": localized(result["warnings"])}
