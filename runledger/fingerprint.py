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
from .patterns import expand_patterns, matches_input, unmatched_patterns
from .python_inputs import local_python_inputs, python_search_roots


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


class UnmatchedInputGlobs(WorkflowError):
    """Required input patterns with no files after exclusions."""

    def __init__(self, patterns: tuple[str, ...]):
        super().__init__("Patrones de entrada sin archivos: " + ", ".join(patterns))
        self.patterns = patterns


class UnavailableWorkingDirectory(WorkflowError):
    """A task's working directory is missing or is not a directory."""

    def __init__(self, path: str | None, code: str):
        super().__init__(f"Directorio de trabajo ausente o no válido: {path}")
        self.path = path
        self.code = code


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


def input_link_fingerprints(workflow: Workflow, names: tuple[str, ...]) -> dict[str, str]:
    """Hash link destinations and resolved paths without recording link text."""
    result = {}
    link_targets: dict[str, str | None] = {}
    for name in names:
        resolved = workflow.path(name)
        candidate = workflow.root
        links = []
        parts = name.split("/")
        for index, part in enumerate(parts):
            candidate = candidate / part
            prefix = "/".join(parts[:index + 1])
            if prefix not in link_targets:
                link_targets[prefix] = os.readlink(candidate) if candidate.is_symlink() else None
            if link_targets[prefix] is not None:
                links.append((prefix, link_targets[prefix]))
        if links or resolved != candidate:
            result[name] = digest_json({"resolved": resolved.relative_to(workflow.root).as_posix(), "links": links})
    return result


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
    workflow: Workflow, task: Task, previous: dict[str, dict[str, Any]], env: dict[str, str],
    *, restored_files: dict[str, tuple[str, int]] | None = None,
) -> dict[str, Any]:
    cwd = workflow.working_directory(task)
    if not cwd.is_dir():
        raise UnavailableWorkingDirectory(task.cwd, "not_directory" if cwd.exists() else "missing")
    # Preview can supply verified artifacts that would be restored before this
    # task starts. Keep their fingerprints in memory without touching the tree.
    restored_files = restored_files or {}
    restored_by_path = {_path_key(workflow.path(name)): value for name, value in restored_files.items()}
    # A matching symlink can point to a declared output that has not been
    # produced yet. Include it when checking ownership, even if it is dangling.
    owners = ({_path_key(workflow.path(output)): owner.name
               for owner in workflow.tasks.values() for output in owner.outputs}
              if task.input_globs or task.python_imports else {})
    glob_inputs = tuple(sorted(set(expand_patterns(workflow, task.input_globs, task.input_excludes,
                                                  available_paths=set(restored_by_path) | set(owners))) |
                               {name for name in restored_files
                                if matches_input(task.input_globs, task.input_excludes, name)}))
    if task.require_input_globs:
        missing = unmatched_patterns(task.input_globs, glob_inputs)
        if missing:
            raise UnmatchedInputGlobs(missing)
    python_roots = python_search_roots(workflow, task, env) if task.python_imports else ()
    python_inputs = local_python_inputs(workflow, task.python_imports, roots=python_roots) if task.python_imports else ()
    if glob_inputs or python_inputs:
        ancestors = set(workflow.plan(list(task.depends_on))) if task.depends_on else set()
        for path in (*glob_inputs, *python_inputs):
            owner = owners.get(_path_key(workflow.path(path)))
            if owner and owner not in ancestors:
                raise WorkflowError(f"{task.name} debe depender de {owner} para leer {path}")
    inputs = tuple(dict.fromkeys((*task.inputs, *glob_inputs, *python_inputs)))
    on_disk = (tuple(name for name in inputs if _path_key(workflow.path(name)) not in restored_by_path)
               if restored_by_path else inputs)
    hashes = hash_files(workflow, on_disk)
    modes = file_modes(workflow, on_disk)
    for name in (inputs if restored_by_path else ()):
        restored = restored_by_path.get(_path_key(workflow.path(name)))
        if restored is not None:
            hashes[name], modes[name] = restored
    links = input_link_fingerprints(workflow, inputs)
    return {
        "format": 4,
        "root": str(workflow.root),
        "platform": platform.platform(),
        "task": task.name,
        "argv": task.argv,
        "env": env,
        "executable": executable_snapshot(cwd, task.argv[0], env),
        **({"cwd": task.cwd, "resolved_cwd": cwd.relative_to(workflow.root).as_posix()} if task.cwd else {}),
        "inputs": hashes,
        "input_modes": modes,
        **({"input_links": links} if links else {}),
        **({"python_imports": task.python_imports, "python_inputs": python_inputs, "python_roots": python_roots}
           if task.python_imports else {}),
        **({"input_globs": task.input_globs, "glob_inputs": glob_inputs} if task.input_globs else {}),
        **({"input_excludes": task.input_excludes} if task.input_excludes else {}),
        **({"require_input_globs": True} if task.require_input_globs else {}),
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
        "input_links": snapshot.get("input_links", {}),
        **({"python_imports": task.python_imports, "python_inputs": list(snapshot["python_inputs"]),
            "python_roots": list(snapshot["python_roots"])}
           if task.python_imports else {}),
        **({"input_globs": list(task.input_globs), "glob_inputs": list(snapshot["glob_inputs"])}
           if task.input_globs else {}),
        **({"input_excludes": list(task.input_excludes)} if task.input_excludes else {}),
        **({"require_input_globs": True} if task.require_input_globs else {}),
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
