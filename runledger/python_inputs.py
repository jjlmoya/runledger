"""Find project-local Python source files referenced by static import statements."""

from __future__ import annotations

import ast
from importlib.util import resolve_name
import os
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from .model import Task, Workflow


def python_search_roots(workflow: Workflow, task: Task, env: dict[str, str] | None = None) -> tuple[str, ...]:
    """Return project-relative import roots, including explicit local PYTHONPATH entries."""
    script = task.python_imports
    if script is None:
        return ()
    if env is None:
        env = dict(task.env)
        env.update({key: os.environ[key] for key in task.pass_env if key in os.environ})
    pythonpath = next((value for key, value in env.items() if key.upper() == "PYTHONPATH"), "")
    candidates = [Path(script).parent, workflow.path(script).parent, workflow.root, workflow.root / "src"]
    if entry_module(task.argv, script):
        # Python -m resolves modules from the working directory.
        candidates.insert(0, workflow.working_directory(task))
    if pythonpath:
        cwd = workflow.working_directory(task)
        candidates.extend(cwd / entry for entry in pythonpath.split(os.pathsep))
    roots = []
    for candidate in candidates:
        # Keep the lexical path so a retargeted directory link is checked again.
        absolute = Path(os.path.abspath(workflow.root / candidate))
        try:
            relative = absolute.relative_to(workflow.root)
            absolute.resolve().relative_to(workflow.root)
        except (ValueError, OSError, RuntimeError):
            continue
        name = relative.as_posix()
        if name not in roots:
            roots.append(name)
    return tuple(roots)


def entry_module(argv: object, script: str) -> str | None:
    """Identify a tracked file executed with Python's -m option."""
    if not isinstance(argv, (list, tuple)):
        return None
    args = argv
    if len(args) < 3 or args[1] != "-m" or not isinstance(args[2], str):
        return None
    module = args[2]
    parts = module.split(".")
    if not all(part.isidentifier() for part in parts):
        return None
    path = "/".join(parts)
    if script == path + ".py" or script.endswith("/" + path + ".py"):
        return module
    if script == path + "/__main__.py" or script.endswith("/" + path + "/__main__.py"):
        return module + ".__main__"
    return None


def task_python_inputs(workflow: Workflow, task: Task, *, roots: Iterable[str] | None = None,
                       extra_paths: Iterable[str] = ()) -> tuple[str, ...]:
    """Resolve the tracked imports using the task's entry point."""
    if not task.python_imports:
        return ()
    if roots is None:
        roots = python_search_roots(workflow, task)
    return local_python_inputs(workflow, task.python_imports, roots=roots, extra_paths=extra_paths,
                               module=entry_module(task.argv, task.python_imports))


def local_python_inputs(workflow: Workflow, script: str, *, roots: Iterable[str] | None = None,
                        extra_paths: Iterable[str] = (), module: str | None = None) -> tuple[str, ...]:
    """Inspect source without importing it. Include declared generated modules when possible."""
    from .model import WorkflowError, is_local_path

    source = workflow.path(script)
    if not source.is_file():
        return ()
    if roots is None:
        roots = (Path(script).parent.as_posix(), source.parent.relative_to(workflow.root).as_posix(), ".", "src")
    roots = tuple(Path(root) for root in roots)
    virtual = {path for path in extra_paths if is_local_path(path)}
    virtual.update(path for task in workflow.tasks.values() for path in task.outputs)
    found: set[str] = set()
    visited: set[tuple[str, str, bool]] = set()
    pending = [(script, module or "", False)]

    def locate(module: str) -> None:
        parts = module.split(".")
        if not all(part.isidentifier() for part in parts):
            return
        for base in roots:
            for index in range(1, len(parts) + 1):
                prefix = parts[:index]
                package = base.joinpath(*prefix, "__init__.py").as_posix()
                candidates = [(package, ".".join(prefix), True)]
                if index == len(parts):
                    candidates.append((base.joinpath(*prefix).with_suffix(".py").as_posix(), module, False))
                for name, qualified, is_package in candidates:
                    if name not in virtual and not (workflow.root / name).is_file():
                        continue
                    workflow.path(name)  # Reject links that leave the project.
                    if name != script:
                        found.add(name)
                    pending.append((name, qualified, is_package))

    if module:
        # Running with -m also executes the containing packages' __init__.py files.
        locate(module)

    while pending:
        name, module, is_package = pending.pop()
        key = (name, module, is_package)
        if key in visited:
            continue
        visited.add(key)
        path = workflow.path(name)
        if not path.is_file():
            continue  # A dependency may generate this module later.
        try:
            tree = ast.parse(path.read_bytes(), filename=name)
        except (OSError, SyntaxError, UnicodeError, ValueError) as exc:
            raise WorkflowError(f"No se pudieron analizar las importaciones de {name}",
                                code="python_imports_unavailable",
                                english=f"Could not inspect Python imports in {name}.") from exc
        package = module if is_package else module.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    locate(alias.name)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    if not package:
                        continue
                    try:
                        base = resolve_name("." * node.level + base, package)
                    except (ImportError, ValueError):
                        continue
                if base:
                    locate(base)
                    for alias in node.names:
                        if alias.name != "*":
                            locate(f"{base}.{alias.name}")
    return tuple(sorted(found))
