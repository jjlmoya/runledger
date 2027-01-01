"""Poll declared source inputs and rerun affected workflow targets."""

from __future__ import annotations

import math
import time
from pathlib import Path
from threading import Event
from typing import Any, Callable

from .engine import run_workflow, validate_run_timeout
from .fingerprint import digest_file, input_link_fingerprints
from .impact import analyze_impact
from .model import Workflow, WorkflowError, _path_key, load_workflow
from .patterns import expand_patterns
from .python_inputs import task_python_inputs


def watch_snapshot(workflow: Workflow, targets: list[str] | None = None) -> dict[str, tuple | None]:
    """Fingerprint external inputs and the manifest, excluding generated outputs."""
    order = workflow.plan(targets)
    outputs = {_path_key(workflow.path(path)) for task in workflow.tasks.values() for path in task.outputs}
    names = {workflow.source_name} if workflow.source_name else set()
    for name in order:
        task = workflow.tasks[name]
        names.update(task.inputs)
        if task.python_imports:
            names.update(task_python_inputs(workflow, task))
        names.update(expand_patterns(workflow, task.input_globs, task.input_excludes))
    watched = []
    for name in sorted(names):
        path = workflow.path(name)
        if name != workflow.source_name and _path_key(path) in outputs:
            continue
        watched.append((name, path))
    links = input_link_fingerprints(workflow, tuple(name for name, _ in watched))
    snapshot = {}
    for name, path in watched:
        if path.is_file():
            snapshot[name] = (digest_file(path), path.stat().st_mode & 0o777, links.get(name))
        else:
            snapshot[name] = (None, None, links[name]) if name in links else None
    return snapshot


def watch_workflow(filename: str | Path, targets: list[str] | None = None, *, interval: float = 0.5,
                   debounce: float = 0.5, jobs: int = 1, stop: Event | None = None,
                   use_cache: bool = True, restore: bool = False, keep_going: bool = False,
                   run_timeout: float | None = None,
                   on_event: Callable[[dict[str, Any]], None] | None = None) -> None:
    """Run once, then rerun affected tasks after source changes settle."""
    for value, label, positive in ((interval, "interval", True), (debounce, "debounce", False)):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and value == 0):
            raise WorkflowError(f"{label} debe ser un número finito {'positivo' if positive else 'no negativo'}")
    if type(jobs) is not int or jobs < 1:
        raise WorkflowError("jobs debe ser un entero positivo")
    validate_run_timeout(run_timeout)
    if restore and not use_cache:
        raise WorkflowError("No se puede restaurar con la caché desactivada")
    stop = stop if stop is not None else Event()
    sink = on_event or (lambda event: None)

    def emit(event: dict[str, Any]) -> None:
        sink({"schema_version": 1, **event})

    path = Path(filename).resolve()
    workflow = None
    last_error = None
    while workflow is None and not stop.is_set():
        try:
            workflow = load_workflow(path)
        except WorkflowError as exc:
            if exc.code == "read_error" and last_error is None:
                raise  # A missing or unreadable initial path is likely a caller error.
            if str(exc) != last_error:
                emit({"event": "watch_error", "error": str(exc)})
                last_error = str(exc)
            if stop.wait(interval):
                return
    if workflow is None:
        return
    workflow.plan(targets)
    baseline = observed = None
    changed_at = 0.0
    last_error = None
    recovering = False
    while not stop.is_set():
        try:
            manifest_hash = digest_file(path)
            if workflow.source_sha256 != manifest_hash:
                workflow = load_workflow(path)
            snapshot = watch_snapshot(workflow, targets)
            if (snapshot.get(workflow.source_name) or (None,))[0] != workflow.source_sha256:
                # The manifest changed while it was being loaded.
                if stop.wait(interval):
                    break
                continue
        except (OSError, WorkflowError) as exc:
            recovering = True
            message = str(exc)
            if message != last_error:
                emit({"event": "watch_error", "error": message})
                last_error = message
            observed = None
            if stop.wait(interval):
                break
            continue
        now = time.monotonic()
        if snapshot != observed:
            observed, changed_at = snapshot, now
        if baseline is None or recovering or (snapshot != baseline and now - changed_at >= debounce):
            paths = [] if baseline is None else sorted(
                name for name in baseline.keys() | snapshot.keys() if baseline.get(name) != snapshot.get(name)
                or (name in baseline) != (name in snapshot))
            selected = targets
            try:
                if baseline is not None and not recovering:
                    impact = analyze_impact(workflow, paths, targets)
                    selected = [task["name"] for task in impact["tasks"]]
                if baseline is None or recovering or selected:
                    emit({"event": "watch_run_started", "paths": paths,
                          "targets": selected or list(workflow.tasks)})
                    result = run_workflow(workflow, selected, jobs=jobs, cancel_event=stop,
                                          use_cache=use_cache, restore=restore, keep_going=keep_going,
                                          run_timeout=run_timeout)
                    emit({"event": "watch_run_finished", "run_id": result["id"], "status": result["status"]})
            except (OSError, WorkflowError) as exc:
                recovering = True
                message = str(exc)
                if message != last_error:
                    emit({"event": "watch_error", "error": message})
                    last_error = message
                if stop.wait(interval):
                    break
                continue
            # Keep the pre-run snapshot so changes during execution are observed next.
            baseline = snapshot
            recovering = False
        last_error = None
        if stop.wait(interval):
            break
