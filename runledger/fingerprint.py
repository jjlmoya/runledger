"""Content fingerprints for declared workflow inputs and dependencies."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
from pathlib import Path
from typing import Any

from .model import Task, Workflow, WorkflowError


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_json(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def hash_files(workflow: Workflow, names: tuple[str, ...]) -> dict[str, str]:
    result = {}
    for name in names:
        path = workflow.path(name)
        if not path.is_file():
            raise WorkflowError(f"Archivo ausente o no regular: {name}")
        result[name] = digest_file(path)
    return result



def file_modes(workflow: Workflow, names: tuple[str, ...]) -> dict[str, int]:
    return {name: workflow.path(name).stat().st_mode & 0o777 for name in names}

def task_environment(task: Task) -> dict[str, str]:
    # Only PATH and the Windows system directory are inherited by default.
    env = {"PATH": os.environ.get("PATH", os.defpath)}
    if os.name == "nt" and "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    env.update(task.env)
    return env


def executable_snapshot(root: Path, argv0: str, env: dict[str, str]) -> dict[str, Any]:
    if os.path.dirname(argv0):
        executable = root / argv0
    else:
        entries = env.get("PATH", os.defpath).split(os.pathsep)
        search_path = os.pathsep.join(str(root / entry) for entry in entries)
        found = shutil.which(argv0, path=search_path)
        if not found:
            return {"sha256": None, "mode": None}
        executable = Path(found)
    if executable.is_file():
        return {"sha256": digest_file(executable), "mode": executable.stat().st_mode & 0o777}
    return {"sha256": None, "mode": None}


def task_snapshot(
    workflow: Workflow, task: Task, previous: dict[str, dict[str, Any]], env: dict[str, str]
) -> dict[str, Any]:
    return {
        "format": 2,
        "root": str(workflow.root),
        "platform": platform.platform(),
        "task": task.name,
        "argv": task.argv,
        "env": env,
        "executable": executable_snapshot(workflow.root, task.argv[0], env),
        "inputs": hash_files(workflow, task.inputs),
        "input_modes": file_modes(workflow, task.inputs),
        "outputs": task.outputs,
        "timeout": task.timeout,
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
