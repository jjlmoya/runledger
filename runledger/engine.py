"""Execute a validated workflow and persist its history."""

from __future__ import annotations

import math
import uuid
from threading import Event
from typing import Any

from .artifacts import ArtifactStore
from .cache import OriginRecords, validate_forced_tasks
from .control import Cancellation
from .events import EventSink, append_event, make_event
from .execution import execute_task
from .fingerprint import digest_file
from .model import Workflow, WorkflowError
from .reproducibility import check_reproducibility
from .resume import load_candidates, resume_targets
from .scheduler import new_result, run_parallel
from .storage import now, run_lock, storage_path, write_json


def validate_run_timeout(run_timeout: float | None) -> None:
    if run_timeout is None:
        return
    try:
        valid = type(run_timeout) in (int, float) and math.isfinite(run_timeout) and run_timeout > 0
    except OverflowError:
        valid = False
    if not valid:
        raise WorkflowError("El tiempo límite de ejecución debe ser un número finito positivo")


def _workflow_source_current(workflow: Workflow) -> bool:
    if not workflow.source_name or not workflow.source_sha256:
        return True  # Programmatically constructed workflows have no source file.
    path = workflow.root / workflow.source_name
    try:
        return not path.is_symlink() and path.is_file() and digest_file(path) == workflow.source_sha256
    except OSError:
        return False


def _changed_outputs(workflow: Workflow, tasks: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Check that completed task outputs still match when the run is sealed."""
    changed = {}
    for task in tasks:
        if task["status"] not in ("succeeded", "cached", "restored", "resumed"):
            continue
        paths = []
        modes = task.get("output_modes")
        for name, digest in task["outputs"].items():
            try:
                path = workflow.path(name)
                matches = (path.is_file() and digest_file(path) == digest
                           and (modes is None or path.stat().st_mode & 0o777 == modes.get(name)))
            except (OSError, WorkflowError):
                matches = False
            if not matches:
                paths.append(name)
        if paths:
            changed[task["name"]] = sorted(paths)
    return changed


def run_workflow(
    workflow: Workflow, targets: list[str] | None = None, *, use_cache: bool = True,
    restore: bool = False, jobs: int = 1, resume: str | None = None, keep_going: bool = False,
    selection: dict[str, Any] | None = None,
    on_event: EventSink | None = None, force: list[str] | None = None,
    run_timeout: float | None = None, cancel_event: Event | None = None,
) -> dict[str, Any]:
    if type(jobs) is not int or jobs < 1:
        raise WorkflowError("jobs debe ser un entero positivo")
    validate_run_timeout(run_timeout)
    if restore and not use_cache:
        raise WorkflowError("No se puede restaurar con la caché desactivada")
    if resume and not use_cache:
        raise WorkflowError("No se puede reanudar con --no-cache")
    if resume and not targets:
        targets = resume_targets(resume, workflow)
    order = workflow.plan(targets)
    forced = validate_forced_tasks(order, force, use_cache=use_cache)
    if not _workflow_source_current(workflow):
        raise WorkflowError("El archivo del flujo cambió. Vuelve a cargarlo antes de ejecutar")
    storage = storage_path(workflow.root)
    run_id = uuid.uuid4().hex
    with run_lock(storage, run_id=run_id):
        if not _workflow_source_current(workflow):
            raise WorkflowError("El archivo del flujo cambió. Vuelve a cargarlo antes de ejecutar")
        # Retention also holds this lock. Keep the source run alive while its
        # results are selected and recorded as references in the new run.
        candidates = load_candidates(resume, workflow.root)
        runs = storage / "runs"
        cache = storage / "cache"
        artifacts = ArtifactStore(storage)
        origins = OriginRecords(workflow.root)
        runs.mkdir(exist_ok=True)
        cache.mkdir(exist_ok=True)
        run_dir = runs / run_id
        run_dir.mkdir()
        cancelled = Cancellation(run_dir / "cancel.request", timeout=run_timeout, external=cancel_event,
                                 source_check=lambda: _workflow_source_current(workflow))
        record_path = run_dir / "record.json"
        record: dict[str, Any] = {
            "id": run_id, "status": "running", "started_at": now(),
            "finished_at": None, "targets": targets or [], "tasks": [], "jobs": jobs,
            "planned_tasks": order, "events_file": "events.jsonl",
            "task_dependencies": {name: list(workflow.tasks[name].depends_on) for name in order},
            "workflow": {"file": workflow.source_name, "sha256": workflow.source_sha256},
            "options": {"use_cache": use_cache, "restore": restore, "resume": resume, "keep_going": keep_going},
        }
        if selection is not None:
            record["selection"] = selection
        if forced:
            record["options"]["force"] = sorted(forced)
        if run_timeout is not None:
            record["options"]["run_timeout"] = run_timeout
        write_json(record_path, record)
        previous: dict[str, dict[str, Any]] = {}
        sink_failed = False
        journal_failed = False

        def emit(kind: str, **fields: Any) -> None:
            nonlocal sink_failed, journal_failed
            event = make_event(kind, run_id, **fields)
            try:
                append_event(run_dir / "events.jsonl", event)
            except BaseException:
                journal_failed = True
                raise
            if on_event is not None and not sink_failed:
                try:
                    on_event(event)
                except BaseException:
                    sink_failed = True
                    raise

        try:
            emit("run_started", jobs=jobs, tasks=list(order))
            if jobs > 1 or keep_going:
                success = run_parallel(
                    workflow, order, jobs, record, record_path, run_dir, cache, artifacts,
                    use_cache=use_cache, restore=restore, candidates=candidates, keep_going=keep_going,
                    origins=origins, cancelled=cancelled, emit=emit, force=forced,
                )
                requested = cancelled.is_set()
                record["status"] = "interrupted" if requested else "succeeded" if success else "failed"
                if requested:
                    record["interruption"] = cancelled.reason
                return record
            for name in order:
                if cancelled.is_set():
                    record.update(status="interrupted", interruption=cancelled.reason)
                    break
                task = workflow.tasks[name]
                result = new_result(name)
                record["tasks"].append(result)
                write_json(record_path, record)
                emit("task_started", task=name)
                try:
                    execute_task(
                        workflow, task, previous, run_dir, cache, artifacts, run_id,
                        result, use_cache=use_cache, restore=restore, cancelled=cancelled,
                        resume_candidate=candidates.get(name), origins=origins, force=name in forced,
                    )
                finally:
                    write_json(record_path, record)
                emit("task_finished", task=name, status=result["status"],
                     elapsed_seconds=result.get("elapsed_seconds"), returncode=result.get("returncode"))
                previous[name] = result
                if cancelled.is_set() or result["status"] == "interrupted":
                    record.update(status="interrupted", interruption=cancelled.reason or "cancel_requested")
                    break
                if result["status"] == "failed":
                    record["status"] = "failed"
                    break
            else:
                record["status"] = "succeeded"
        except BaseException as exc:
            record["status"] = "interrupted"
            if isinstance(exc, KeyboardInterrupt):
                record["interruption"] = "cancel_requested"
            for task in record["tasks"]:
                if task["status"] == "running":
                    task["status"] = "interrupted"
            raise
        finally:
            if record["status"] == "succeeded":
                cancelled.check_source(force=True)
                if not cancelled.is_set():
                    changed = _changed_outputs(workflow, record["tasks"])
                    cancelled.check_source(force=True)
                    if not cancelled.is_set() and changed:
                        record.update(status="interrupted", interruption="outputs_changed", changed_outputs=changed)
                    elif not cancelled.is_set():
                        verification = check_reproducibility(record, workflow)
                        cancelled.check_source(force=True)
                        if not cancelled.is_set() and verification["status"] != "verified":
                            record.update(status="interrupted", interruption="fingerprint_unverified",
                                          fingerprint_checks=[task for task in verification["tasks"]
                                                              if task["status"] != "match"])
                if cancelled.is_set():
                    record.pop("changed_outputs", None)
                    record.pop("fingerprint_checks", None)
                    record.update(status="interrupted", interruption=cancelled.reason)
            record["finished_at"] = now()
            write_json(record_path, record)
            if not journal_failed:
                emit("run_finished", status=record["status"])
        return record


