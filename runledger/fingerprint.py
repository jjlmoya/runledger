"""Content fingerprints for declared workflow inputs and dependencies."""

from __future__ import annotations

import hashlib
import json
import os
import platform
from pathlib import Path
from typing import Any

from .model import Task, Workflow, WorkflowError, _path_key
from .executable import resolve_executable
from .patterns import expand_patterns


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_json(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class UnavailableInputs(WorkflowError):
    """Declared input paths that cannot be read as regular files."""

    def __init__(self, issues: list[dict[str, str]]):
        super().__init__("Archivo ausente o no regular: " + ", ".join(item["path"] for item in issues))
        self.issues = issues


def hash_files(workflow: Workflow, names: tuple[str, ...]) -> dict[str, str]:
    paths = [(name, workflow.path(name)) for name in names]
    issues = [{"path": name, "code": "input_not_file" if path.exists() else "input_missing"}
              for name, path in paths if not path.is_file()]
    if issues:
        raise UnavailableInputs(issues)
    result = {}
    for name, path in paths:
        result[name] = digest_file(path)
    return result



def file_modes(workflow: Workflow, names: tuple[str, ...]) -> dict[str, int]:
    return {name: workflow.path(name).stat().st_mode & 0o777 for name in names}

class MissingEnvironment(WorkflowError):
    """A required inherited variable is absent."""

    def __init__(self, names: list[str]):
        super().__init__("Variables de entorno ausentes: " + ", ".join(names))
        self.names = names


def task_environment(task: Task, *, require_all: bool = True) -> dict[str, str]:
    # Only PATH and the Windows system directory are inherited by default.
    env = {"PATH": os.environ.get("PATH", os.defpath)}
    if os.name == "nt" and "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    missing = [key for key in task.pass_env if key not in os.environ]
    if missing and require_all:
        raise MissingEnvironment(missing)
    env.update({key: os.environ[key] for key in task.pass_env if key in os.environ})
    env.update(task.env)
    if os.name == "nt":
        env = {key.upper(): value for key, value in env.items()}
    return env


def executable_snapshot(root: Path, argv0: str, env: dict[str, str]) -> dict[str, Any]:
    executable = resolve_executable(root, argv0, env)
    if executable is not None:
        return {"path": str(executable), "sha256": digest_file(executable),
                "mode": executable.stat().st_mode & 0o777}
    return {"path": None, "sha256": None, "mode": None}


def task_snapshot(
    workflow: Workflow, task: Task, previous: dict[str, dict[str, Any]], env: dict[str, str]
) -> dict[str, Any]:
    cwd = workflow.working_directory(task)
    if not cwd.is_dir():
        raise WorkflowError(f"Directorio de trabajo ausente o no válido: {task.cwd}")
    glob_inputs = expand_patterns(workflow, task.input_globs, task.input_excludes)
    if glob_inputs:
        owners = {_path_key(workflow.path(output)): owner.name
                  for owner in workflow.tasks.values() for output in owner.outputs}
        ancestors = set(workflow.plan(list(task.depends_on))) if task.depends_on else set()
        for path in glob_inputs:
            owner = owners.get(_path_key(workflow.path(path)))
            if owner and owner not in ancestors:
                raise WorkflowError(f"{task.name} debe depender de {owner} para leer {path}")
    inputs = tuple(dict.fromkeys((*task.inputs, *glob_inputs)))
    return {
        "format": 4,
        "root": str(workflow.root),
        "platform": platform.platform(),
        "task": task.name,
        "argv": task.argv,
        "env": env,
        "executable": executable_snapshot(cwd, task.argv[0], env),
        **({"cwd": task.cwd, "resolved_cwd": cwd.relative_to(workflow.root).as_posix()} if task.cwd else {}),
        "inputs": hash_files(workflow, inputs),
        "input_modes": file_modes(workflow, inputs),
        **({"input_globs": task.input_globs, "glob_inputs": glob_inputs} if task.input_globs else {}),
        **({"input_excludes": task.input_excludes} if task.input_excludes else {}),
        "outputs": task.outputs,
        "timeout": task.timeout,
        **({"resources": task.resources} if task.resources else {}),
        **({"total_timeout": task.total_timeout} if task.total_timeout is not None else {}),
        **({"retries": task.retries} if task.retries else {}),
        **({"retry_delay": task.retry_delay} if task.retry_delay else {}),
        **({"retry_codes": task.retry_codes} if task.retry_codes is not None else {}),
        "dependencies": {
            name: {
                "fingerprint": previous[name]["fingerprint"],
                "outputs": previous[name]["outputs"],
                "output_modes": previous[name].get("output_modes"),
            }
            for name in task.depends_on
        },
    }


def fingerprint_task(
    workflow: Workflow, task: Task, previous: dict[str, dict[str, Any]], env: dict[str, str]
) -> str:
    return digest_json(task_snapshot(workflow, task, previous, env))


def snapshot_provenance(task: Task, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Store the inspectable parts of a snapshot without environment values."""
    return {
        "argv": list(task.argv),
        **({"cwd": snapshot["cwd"], "resolved_cwd": snapshot["resolved_cwd"]} if task.cwd else {}),
        "inputs": snapshot["inputs"],
        "input_modes": snapshot["input_modes"],
        **({"input_globs": list(task.input_globs), "glob_inputs": list(snapshot["glob_inputs"])}
           if task.input_globs else {}),
        **({"input_excludes": list(task.input_excludes)} if task.input_excludes else {}),
        "dependencies": snapshot["dependencies"],
        "environment_keys": sorted(snapshot["env"]),
        "environment_sha256": digest_json(snapshot["env"]),
        "executable": snapshot["executable"],
        "fingerprint_format": snapshot["format"],
        "platform": snapshot["platform"],
        "outputs": list(task.outputs),
        "timeout": task.timeout,
        **({"resources": list(task.resources)} if task.resources else {}),
        **({"total_timeout": task.total_timeout} if task.total_timeout is not None else {}),
        "retries": task.retries,
        "retry_delay": task.retry_delay,
        **({"retry_codes": list(task.retry_codes)} if task.retry_codes is not None else {}),
    }
