"""Predict cache reuse without running commands or modifying project state."""

from __future__ import annotations

from typing import Any

from .artifacts import ArtifactStore, prepare_restore
from .cache import OriginRecords, inspect_entry, validate_forced_tasks
from .executable import executable_path_keys
from .fingerprint import (MissingEnvironment, UnavailableInputs, UnmatchedInputGlobs, digest_json, file_modes, snapshot_provenance,
                          task_environment, task_snapshot)
from .model import Workflow, WorkflowError, _path_key
from .resume import load_candidates, matches, resume_targets
from .storage import storage_path


def preview_workflow(workflow: Workflow, targets: list[str] | None = None, *,
                     restore: bool = False, resume: str | None = None,
                     use_cache: bool = True, force: list[str] | None = None) -> list[dict[str, Any]]:
    return _preview_workflow(workflow, targets, restore=restore, resume=resume, use_cache=use_cache, force=force)


def _preview_workflow(workflow: Workflow, targets: list[str] | None = None, *,
                      restore: bool = False, resume: str | None = None, use_cache: bool = True,
                      force: list[str] | None = None,
                      provenance: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if not use_cache and (restore or resume):
        raise WorkflowError("No se puede restaurar ni reanudar con la caché desactivada")
    if resume and not targets:
        targets = resume_targets(resume, workflow)
    order = workflow.plan(targets)
    forced = validate_forced_tasks(order, force, use_cache=use_cache)
    candidates = load_candidates(resume, workflow)
    storage = storage_path(workflow.root)
    cache = storage / "cache"
    store = ArtifactStore(storage)
    origins = OriginRecords(workflow.root)
    known: dict[str, dict[str, Any]] = {}
    restored_files: dict[str, tuple[str, int]] = {}
    blocked: set[str] = set()
    results = []
    for name in order:
        task = workflow.tasks[name]
        result: dict[str, Any] = {"name": name}
        results.append(result)
        blocked_dependencies = [dep for dep in task.depends_on if dep in blocked]
        if blocked_dependencies:
            result.update(status="blocked", reason="dependency_blocked", dependencies=blocked_dependencies)
            blocked.add(name)
            continue
        unknown = [dep for dep in task.depends_on if dep not in known]
        if unknown:
            result.update(status="deferred", reason="dependency_pending" if restore else "dependency_will_run",
                          dependencies=unknown)
            continue
        try:
            cwd = workflow.working_directory(task)
            if not cwd.is_dir():
                # Restoring a dependency may create this directory. Its
                # executable lookup must wait until the directory exists.
                creators = [dep for dep in task.depends_on if any(
                    cwd in workflow.path(path).parents and path in restored_files
                    for ancestor in workflow.plan([dep]) if ancestor in known
                    for path in known[ancestor]["outputs"]
                )]
                if not cwd.exists() and creators:
                    result.update(status="deferred", reason="dependency_pending", dependencies=creators)
                    continue
                result.update(status="blocked", reason="working_directory_not_directory" if cwd.exists() else "working_directory_missing",
                              path=task.cwd)
                blocked.add(name)
                continue
            env = task_environment(task)
            if restored_files:
                # The restored source may have different imports than the file on disk.
                if task.python_imports and any(path.endswith(".py") for path in restored_files):
                    result.update(status="deferred", reason="dependency_pending")
                    continue
                restored_keys = {_path_key(workflow.path(path)) for path in restored_files}
                # Lookup may change when a dependency restores an executable.
                if executable_path_keys(cwd, task.argv[0], env) & restored_keys:
                    result.update(status="deferred", reason="dependency_pending")
                    continue
            snapshot = task_snapshot(workflow, task, known, env, restored_files=restored_files)
            if snapshot["executable"]["path"] is None:
                result.update(status="blocked", reason="unavailable_executable",
                              error=f"Ejecutable no encontrado o no ejecutable: {task.argv[0]}")
                blocked.add(name)
                continue
            if provenance is not None:
                # Keep environment values out of the comparison data.
                provenance[name] = snapshot_provenance(task, snapshot)
            fingerprint = digest_json(snapshot)
            result["fingerprint"] = fingerprint
            candidate = candidates.get(name)
            if name in forced:
                result.update(status="execute", reason="forced")
                continue
            if matches(candidate, workflow, task, fingerprint):
                previous = candidate["task"]
                result.update(status="resumed", reason="resumed", resumed_from=candidate["run_id"])
                known[name] = {"fingerprint": fingerprint, "outputs": previous["outputs"],
                               "output_modes": previous["output_modes"]}
                continue
            if not task.cache:
                result.update(status="execute", reason="disabled")
                continue
            if not use_cache:
                result.update(status="execute", reason="forced")
                continue
            decision = inspect_entry(cache / (fingerprint + ".json"), workflow, task,
                                     fingerprint=fingerprint, origins=origins)
            result.update(reason=decision.reason, paths=list(decision.paths))
            if decision.reason == "hit" and decision.record is not None:
                result["status"] = "cached"
                known[name] = {"fingerprint": fingerprint, "outputs": decision.record["outputs"],
                               "output_modes": decision.record.get("modes")}
                # Older cache entries have no recorded modes, so read the current files.
                if known[name]["output_modes"] is None:
                    known[name]["output_modes"] = file_modes(workflow, task.outputs)
            elif (restore and decision.reason in ("missing_outputs", "changed_outputs")
                  and decision.record is not None):
                entry = decision.record
                try:
                    destinations = prepare_restore(store, workflow, entry["outputs"], entry.get("modes"))
                except (OSError, WorkflowError) as exc:
                    result.update(status="blocked", reason="unavailable_restore", error=str(exc))
                    blocked.add(name)
                    continue
                if destinations is None:
                    result.update(status="execute", reason="artifact_unavailable")
                else:
                    result.update(status="restorable", reason="restored")
                    known[name] = {"fingerprint": fingerprint, "outputs": entry["outputs"],
                                   "output_modes": entry["modes"]}
                    restored_files.update({path: (digest, entry["modes"][path])
                                           for path, digest in entry["outputs"].items()})
            else:
                result["status"] = "execute"
        except MissingEnvironment as exc:
            result.update(status="blocked", reason="missing_environment", variables=exc.names)
            blocked.add(name)
        except UnavailableInputs as exc:
            result.update(status="blocked", reason="unavailable_input", issues=exc.issues, error=str(exc))
            blocked.add(name)
        except UnmatchedInputGlobs as exc:
            result.update(status="blocked", reason="unmatched_input_globs", patterns=list(exc.patterns), error=str(exc))
            blocked.add(name)
        except (OSError, WorkflowError) as exc:
            result.update(status="blocked", reason="unavailable_input", error=str(exc))
            blocked.add(name)
    return results
