"""Execute one task and record its cache decision and output."""

from __future__ import annotations

import subprocess
import os
from contextlib import nullcontext
import tempfile
from threading import Event
import time
from pathlib import Path
from typing import Any

from .artifacts import ArtifactStore, capture_outputs, restore_outputs
from .cache import CacheDecision, OriginRecords, inspect_entry
from .control import Cancellation, RunCancelled
from .executable import UnavailableExecutable
from .fingerprint import (MissingEnvironment, UnavailableInputs, UnmatchedInputGlobs, UnavailableWorkingDirectory, digest_json, file_modes, hash_files,
                          snapshot_provenance, task_environment, task_snapshot)
from .model import Task, Workflow, WorkflowError
from .patterns import matches_pattern
from .process import run_process
from .storage import write_json
from .resume import matches


class TaskDeadlineExceeded(Exception):
    """The task exhausted its combined execution and retry budget."""


def execute_task(
    workflow: Workflow, task: Task, previous: dict[str, dict[str, Any]],
    run_dir: Path, cache: Path, artifacts: ArtifactStore, run_id: str,
    result: dict[str, Any], *, use_cache: bool, restore: bool,
    resume_candidate: dict[str, Any] | None = None, cancelled: Event | Cancellation | None = None,
    origins: OriginRecords | None = None, force: bool = False,
) -> dict[str, Any]:
    name = task.name
    started = time.monotonic()
    try:
        if cancelled is not None and cancelled.is_set():
            raise RunCancelled(getattr(cancelled, "reason", None))

        def check_dependencies() -> None:
            changed = {}
            for dependency in task.depends_on:
                record = previous[dependency]
                outputs = record["outputs"]
                paths = []
                for path, digest in outputs.items():
                    try:
                        matches = (hash_files(workflow, (path,))[path] == digest
                                   and (record.get("output_modes") is None or
                                        file_modes(workflow, (path,))[path] == record["output_modes"].get(path)))
                    except (OSError, WorkflowError):
                        matches = False
                    if not matches:
                        paths.append(path)
                if paths:
                    changed[dependency] = sorted(paths)
            if changed:
                result["snapshot_changes"] = ["dependencies"]
                result["snapshot_dependencies"] = changed
                raise WorkflowError("Las salidas de la dependencia cambiaron: " + ", ".join(changed))

        check_dependencies()
        env = task_environment(task)
        snapshot = task_snapshot(workflow, task, previous, env)
        fingerprint = digest_json(snapshot)
        result["fingerprint"] = fingerprint
        result["provenance"] = snapshot_provenance(task, snapshot)
        if snapshot["executable"]["path"] is None:
            raise UnavailableExecutable(task.argv[0])

        def check_snapshot() -> None:
            check_dependencies()
            try:
                current = task_snapshot(workflow, task, previous, env)
            except UnavailableInputs as exc:
                result["snapshot_changes"] = ["inputs"]
                result["snapshot_paths"] = sorted({item["path"] for item in exc.issues})
                raise WorkflowError("Las entradas cambiaron durante la tarea") from exc
            except UnmatchedInputGlobs as exc:
                result["snapshot_changes"] = ["inputs", "glob_inputs"]
                result["snapshot_paths"] = sorted(path for path in snapshot["inputs"]
                                                  if any(matches_pattern(pattern, path) for pattern in exc.patterns))
                raise WorkflowError("Las entradas cambiaron durante la tarea") from exc
            if current != snapshot:
                result["snapshot_changes"] = sorted(
                    key for key in snapshot.keys() | current.keys() if snapshot.get(key) != current.get(key)
                )
                before, after = snapshot["inputs"], current["inputs"]
                old_modes, new_modes = snapshot["input_modes"], current["input_modes"]
                old_links, new_links = snapshot.get("input_links", {}), current.get("input_links", {})
                paths = sorted(path for path in before.keys() | after.keys()
                               if before.get(path) != after.get(path) or old_modes.get(path) != new_modes.get(path)
                               or old_links.get(path) != new_links.get(path))
                if paths:
                    result["snapshot_paths"] = paths
                raise WorkflowError("Las entradas o el ejecutable cambiaron durante la tarea")

        if not force and matches(resume_candidate, workflow, task, fingerprint):
            check_snapshot()
            result.update(status="resumed", outputs=resume_candidate["task"]["outputs"],
                          output_modes=resume_candidate["task"]["output_modes"],
                          resumed_from=resume_candidate["run_id"],
                          cache={"reason": "resumed", "paths": []})
            return result
        entry = cache / (fingerprint + ".json")
        if force:
            decision = CacheDecision("forced")
        elif not task.cache:
            decision = CacheDecision("disabled")
        elif not use_cache:
            decision = CacheDecision("forced")
        else:
            decision = inspect_entry(entry, workflow, task, fingerprint=fingerprint, origins=origins)
        if (restore and decision.reason in ("missing_outputs", "changed_outputs")
                and decision.record is not None):
            entry_record = decision.record
            restored = restore_outputs(
                artifacts, workflow, entry_record["outputs"], entry_record.get("modes")
            )
            decision = CacheDecision(
                "restored" if restored else "artifact_unavailable",
                decision.paths, entry_record,
            )
        result["cache"] = decision.summary()
        if decision.reason in ("hit", "restored") and decision.record is not None:
            check_snapshot()
            result.update(status="cached" if decision.reason == "hit" else "restored",
                          outputs=decision.record["outputs"], output_modes=file_modes(workflow, task.outputs),
                          cached_from=decision.record["run_id"])
        else:
            if task.cache:
                entry.unlink(missing_ok=True)
            stdout_path = run_dir / (name + ".stdout")
            stderr_path = run_dir / (name + ".stderr")
            result["stdout"] = stdout_path.name
            result["stderr"] = stderr_path.name
            if task.retries:
                result["attempts"] = []
            deadline = (time.monotonic() + task.total_timeout) if task.total_timeout is not None else None

            def remaining_budget() -> float | None:
                if deadline is None:
                    return None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TaskDeadlineExceeded()
                # Adding the timeout to a large clock value can round upward.
                return min(remaining, task.total_timeout)

            with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                for attempt in range(1, task.retries + 2):
                    if attempt > 1:
                        check_snapshot()
                        if task.retry_delay:
                            remaining = remaining_budget()
                            delay = task.retry_delay if remaining is None else min(task.retry_delay, remaining)
                            if cancelled is None:
                                time.sleep(delay)
                            elif cancelled.wait(delay):
                                raise RunCancelled(getattr(cancelled, "reason", None))
                            if remaining is not None and remaining <= task.retry_delay:
                                raise TaskDeadlineExceeded()
                            check_snapshot()
                    remaining = remaining_budget()
                    budget_limited = remaining is not None and (task.timeout is None or remaining <= task.timeout)
                    attempt_timeout = remaining if budget_limited else task.timeout
                    log_start = {"stdout": os.fstat(stdout.fileno()).st_size,
                                 "stderr": os.fstat(stderr.fileno()).st_size} if task.retries else {}
                    attempt_started = time.monotonic()

                    def record_attempt(status: str, code: int | None) -> None:
                        if task.retries:
                            result["attempts"].append({
                                "number": attempt, "status": status, "returncode": code,
                                "elapsed_seconds": round(time.monotonic() - attempt_started, 6),
                                "log_ranges": {"stdout": [log_start["stdout"], os.fstat(stdout.fileno()).st_size],
                                               "stderr": [log_start["stderr"], os.fstat(stderr.fileno()).st_size]},
                            })

                    try:
                        # Timestamp-based .pyc files can be stale after a same-size edit
                        # within one second. Use an empty cache location for tracked scripts.
                        cache_dir = tempfile.TemporaryDirectory(prefix="runledger-pycache-") if task.python_imports else nullcontext()
                        with cache_dir as isolated_cache:
                            process_env = ({**env, "PYTHONPYCACHEPREFIX": isolated_cache, "PYTHONDONTWRITEBYTECODE": "1"}
                                           if isolated_cache else env)
                            returncode = run_process(
                                task.argv, cwd=workflow.working_directory(task), env=process_env, stdout=stdout, stderr=stderr,
                                timeout=attempt_timeout, cancelled=cancelled,
                            )
                    except subprocess.TimeoutExpired:
                        record_attempt("timeout", None)
                        if budget_limited:
                            raise TaskDeadlineExceeded()
                        if attempt > task.retries:
                            raise
                        continue
                    except RunCancelled:
                        record_attempt("interrupted", None)
                        raise
                    record_attempt("succeeded" if returncode == 0 else "failed", returncode)
                    if returncode == 0 or (task.retry_codes is not None and returncode not in task.retry_codes):
                        break
            result["returncode"] = returncode
            if returncode != 0:
                raise WorkflowError(f"El comando terminó con código {returncode}")
            check_snapshot()
            result["outputs"] = hash_files(workflow, task.outputs)
            result["output_modes"] = file_modes(workflow, task.outputs)
            result["status"] = "succeeded"
            if task.cache:
                modes = capture_outputs(artifacts, workflow, result["outputs"])
                write_json(entry, {"run_id": run_id, "outputs": result["outputs"], "modes": modes})
    except RunCancelled as exc:
        result.update(status="interrupted", error=str(exc))
    except TaskDeadlineExceeded:
        result.update(status="failed", failure_kind="task_deadline",
                      error=f"Tiempo límite total agotado ({task.total_timeout:g} s)")
    except subprocess.TimeoutExpired:
        detail = f" ({task.timeout:g} s)" if task.timeout is not None else ""
        result.update(status="failed", failure_kind="timeout", error="Tiempo límite agotado" + detail)
    except (OSError, WorkflowError) as exc:
        kind = ("snapshot_changed" if result.get("snapshot_changes") else
                "exit_code" if result.get("returncode") not in (None, 0) else
                "unavailable_executable" if isinstance(exc, UnavailableExecutable) else
                "unavailable_working_directory" if isinstance(exc, UnavailableWorkingDirectory) else
                "missing_environment" if isinstance(exc, MissingEnvironment) else
                "unmatched_input_globs" if isinstance(exc, UnmatchedInputGlobs) else
                "unavailable_file" if isinstance(exc, UnavailableInputs) else
                "os_error" if isinstance(exc, OSError) else "task_error")
        result.update(status="failed", failure_kind=kind, error=str(exc))
        if isinstance(exc, MissingEnvironment):
            result["failure_details"] = {"variables": exc.names}
        elif isinstance(exc, UnavailableExecutable) and exc.label:
            result["failure_details"] = {"executable": exc.label}
        elif isinstance(exc, UnavailableInputs):
            result["failure_details"] = {"files": exc.issues}
        elif isinstance(exc, UnmatchedInputGlobs):
            result["failure_details"] = {"patterns": list(exc.patterns)}
        elif isinstance(exc, UnavailableWorkingDirectory):
            result["failure_details"] = {"directory_status": exc.code, "directory": exc.path}
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - started, 6)
    return result
