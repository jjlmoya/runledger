"""Find tasks potentially affected by declared file changes without executing them."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Any

from .model import Workflow, WorkflowError, _path_key
from .patterns import linked_input_targets, matches_input
from .python_inputs import local_python_inputs, python_search_roots


def analyze_impact(workflow: Workflow, paths: list[str],
                   targets: list[str] | None = None, *, git_paths: list[str] | None = None) -> dict[str, Any]:
    """Follow declared dependencies from changed inputs and outputs in plan order."""
    changed: dict[str, str] = {}
    for path, from_git in [(p, False) for p in paths] + [(p, True) for p in (git_paths or [])]:
        # Git can report unrelated symlinks pointing outside the project.
        # Keep their names for the unmatched list without following them.
        parts = path.split("/")
        if (not path or "\\" in path or "\0" in path or any(part in ("", ".", "..") for part in parts)
                or parts[0].casefold() == ".runledger" or re.match(r"^[A-Za-z]:", path)):
            raise WorkflowError(f"Ruta de archivo no válida: {path!r}", code="unsafe_path")
        try:
            resolved = workflow.path(path)
        except WorkflowError:
            if not from_git:
                raise
            candidate = workflow.root / path
            try:
                outside = not candidate.resolve().is_relative_to(workflow.root)
            except (OSError, RuntimeError):
                outside = any(part.is_symlink() for part in (candidate, *candidate.parents)
                              if part.is_relative_to(workflow.root))
            if not outside:
                raise
            resolved = candidate
        changed.setdefault(_path_key(resolved), path)
    matched: set[str] = set()
    source_key = _path_key(workflow.path(workflow.source_name)) if workflow.source_name else None
    workflow_changed = source_key is not None and source_key in changed
    if workflow_changed:
        matched.add(source_key)
    affected: set[str] = set()
    linked_targets: dict[tuple[tuple[str, ...], tuple[str, ...]], set[str]] = {}
    results = []
    for name in workflow.plan(targets):
        task = workflow.tasks[name]
        python_inputs = (local_python_inputs(workflow, task.python_imports, roots=python_search_roots(workflow, task),
                                            extra_paths=changed.values()) if task.python_imports else ())
        task_inputs = (*task.inputs, *python_inputs)
        inputs = list(dict.fromkeys(path for path in task_inputs if _path_key(workflow.path(path)) in changed))
        glob_matches = {key: path for key, path in changed.items()
                        if matches_input(task.input_globs, task.input_excludes, path)}
        if changed and task.input_globs:
            patterns = (task.input_globs, task.input_excludes)
            if patterns not in linked_targets:
                linked_targets[patterns] = linked_input_targets(workflow, *patterns)
            glob_matches.update({key: path for key, path in changed.items() if key in linked_targets[patterns]})
        inputs.extend(path for path in glob_matches.values() if path not in inputs)
        outputs = [path for path in task.outputs if _path_key(workflow.path(path)) in changed]
        dependencies = [dep for dep in task.depends_on if dep in affected]
        if not (workflow_changed or inputs or outputs or dependencies):
            continue
        affected.add(name)
        matched.update(_path_key(workflow.path(path)) for path in task_inputs + task.outputs
                       if _path_key(workflow.path(path)) in changed)
        matched.update(glob_matches)
        results.append({"name": name, "inputs": inputs, "outputs": outputs, "dependencies": dependencies})
    return {"paths": list(changed.values()), "workflow_changed": workflow_changed,
            "unmatched": [path for key, path in changed.items() if key not in matched],
            "tasks": results}


def select_affected(workflow: Workflow, targets: list[str] | None, paths: list[str] | None,
                    *, git: bool = False, base: str | None = None) -> dict[str, Any] | None:
    """Resolve the same change selection for execution and read-only previews."""
    if not paths and not git and base is None:
        return None
    changed = git_changed_paths(workflow.root, base) if git or base is not None else []
    return {"impact": analyze_impact(workflow, paths or [], targets, git_paths=changed), "scope": targets or [],
            "git": git or base is not None, "base": base}


def git_changed_paths(root: Path, base: str | None = None) -> list[str]:
    """Read changed paths, optionally comparing the working tree with a Git revision."""
    def git(*args: str) -> bytes:
        try:
            result = subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WorkflowError("No se pudo consultar Git") from exc
        if result.returncode:
            raise WorkflowError("El proyecto no está en un repositorio Git accesible")
        return result.stdout

    try:
        top = Path(os.fsdecode(git("rev-parse", "--show-toplevel").removesuffix(b"\n"))).resolve()
        prefix = PurePosixPath(root.resolve().relative_to(top).as_posix())
        if base is not None:
            if not base or len(base) > 1024 or "\0" in base:
                raise WorkflowError("Referencia Git no válida")
            try:
                revision = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
            except WorkflowError as exc:
                raise WorkflowError("Referencia Git no válida o inaccesible") from exc
            if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", revision):
                raise WorkflowError("Referencia Git no válida")
            tracked = git("diff", "--no-ext-diff", "--no-textconv", "--no-relative", "--no-renames",
                          "--name-only", "-z", revision.decode("ascii"), "--", ".", ":(exclude).runledger")
            untracked = git("ls-files", "--others", "--exclude-standard", "--full-name", "-z", "--", ".", ":(exclude).runledger")
            entries = iter(entry for entry in (tracked + untracked).split(b"\0") if entry)
        else:
            status = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--", ".", ":(exclude).runledger")
            entries = iter(status.split(b"\0"))
        paths = []
        for entry in entries:
            if not entry:
                continue
            if base is None:
                if len(entry) < 4 or entry[2:3] != b" ":
                    raise ValueError("Estado de Git inválido")
                names = [entry[3:]]
                if b"R" in entry[:2] or b"C" in entry[:2]:
                    names.append(next(entries))
            else:
                names = [entry]
            for name in names:
                path = PurePosixPath(name.decode("utf-8"))
                if path.is_relative_to(prefix):
                    paths.append(path.relative_to(prefix).as_posix())
        return list(dict.fromkeys(paths))
    except WorkflowError:
        raise
    except (ValueError, UnicodeError, StopIteration) as exc:
        raise WorkflowError("Git devolvió rutas que no se pudieron interpretar") from exc
