"""Check whether a recorded run still has the same execution fingerprint."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .executable import executable_label
from .fingerprint import (MissingEnvironment, UnavailableInputs, UnmatchedInputGlobs, UnavailableWorkingDirectory, digest_json,
                          snapshot_provenance, task_environment, task_snapshot)
from .model import Workflow, WorkflowError, is_local_path
from .patterns import matches_pattern, valid_pattern


def check_reproducibility(record: dict[str, Any], workflow: Workflow) -> dict[str, Any]:
    """Compare current definitions and environment using recorded dependency results.

    No commands are executed. A changed dependency invalidates its consumers even
    when the recorded output happens to remain on disk.
    """
    planned = record.get("planned_tasks")
    targets = record.get("targets")
    if (not isinstance(planned, list) or not planned or any(not isinstance(n, str) for n in planned)
            or len(set(planned)) != len(planned) or not isinstance(targets, list)
            or any(not isinstance(n, str) for n in targets)):
        return {"status": "unverifiable", "reason": "missing_plan", "tasks": []}
    source = record.get("workflow")
    if not isinstance(source, dict) or "file" not in source:
        return {"status": "unverifiable", "reason": "missing_workflow", "tasks": []}
    if source["file"] != workflow.source_name:
        return {"status": "changed", "reason": "workflow_changed", "tasks": []}
    try:
        current_plan = workflow.plan(targets or None)
    except WorkflowError:
        return {"status": "changed", "reason": "plan_changed", "tasks": []}
    if current_plan != planned:
        return {"status": "changed", "reason": "plan_changed", "tasks": [], "current_plan": current_plan}
    recorded = {task["name"]: task for task in record["tasks"]}
    checks = []
    accepted: dict[str, dict[str, Any]] = {}
    changed = set()
    for name in planned:
        task = workflow.tasks[name]
        previous = recorded.get(name)
        check: dict[str, Any] = {"name": name}
        checks.append(check)
        changed_dependencies = [dep for dep in task.depends_on if dep in changed]
        if changed_dependencies:
            check.update(status="changed", reason="dependency_changed", dependencies=changed_dependencies)
            changed.add(name)
            continue
        unavailable_dependencies = [dep for dep in task.depends_on if dep not in accepted]
        if unavailable_dependencies:
            check.update(status="unverifiable", reason="dependency_unverifiable", dependencies=unavailable_dependencies)
            continue
        if (previous is None or previous.get("status") not in ("succeeded", "cached", "restored", "resumed")
                or not isinstance(previous.get("fingerprint"), str)
                or not isinstance(previous.get("provenance"), dict)):
            check.update(status="unverifiable", reason="missing_recorded_result")
            continue
        try:
            snapshot = task_snapshot(workflow, task, accepted, task_environment(task))
            current = snapshot_provenance(task, snapshot)
            missing_executable = snapshot["executable"]["path"] is None
            if not missing_executable and digest_json(snapshot) == previous["fingerprint"]:
                check.update(status="match")
                accepted[name] = previous
                continue
            old = previous["provenance"]
            fields = sorted({"environment" if key.startswith("environment_") else key
                             for key in old.keys() | current.keys() if old.get(key) != current.get(key)})
            if missing_executable:
                check["executable_unavailable"] = True
                label = executable_label(task.argv[0])
                if label:
                    check["executable"] = label
                # Other changed fields remain observable even if the tool is absent.
                if not set(fields) - {"executable"}:
                    check.update(status="unverifiable", reason="unavailable_executable")
                    continue
            check.update(status="changed", reason="fingerprint_changed", fields=fields or ["fingerprint"])
            old_inputs, new_inputs = old.get("inputs"), current["inputs"]
            old_modes, new_modes = old.get("input_modes"), current["input_modes"]
            old_links, new_links = old.get("input_links", {}), current.get("input_links", {})
            if not isinstance(old_links, dict):
                old_links = {}
            if isinstance(old_inputs, dict) and isinstance(old_modes, dict):
                paths = sorted(path for path in old_inputs.keys() | new_inputs.keys()
                               if is_local_path(path) and (old_inputs.get(path) != new_inputs.get(path)
                                   or old_modes.get(path) != new_modes.get(path)
                                   or old_links.get(path) != new_links.get(path)))
                if paths:
                    check["paths"] = paths
            changed.add(name)
        except UnmatchedInputGlobs as exc:
            patterns = [p for p in exc.patterns if is_local_path(p) and valid_pattern(p)]
            provenance = previous["provenance"]
            fields = []
            for key, value in (("input_globs", list(task.input_globs)),
                               ("input_excludes", list(task.input_excludes)), ("require_input_globs", True)):
                if provenance.get(key, False if key == "require_input_globs" else []) != value:
                    fields.append(key)
            check.update(status="changed", reason="required_input_globs_missing", fields=fields)
            if patterns:
                check["patterns"] = patterns
            old = provenance.get("glob_inputs", [])
            if isinstance(old, list):
                paths = sorted({path for path in old if is_local_path(path)
                                and any(matches_pattern(pattern, path) for pattern in patterns)})
                if paths:
                    check["paths"] = paths
                    check["fields"].append("glob_inputs")
            changed.add(name)
        except MissingEnvironment as exc:
            check.update(status="unverifiable", reason="missing_environment", variables=exc.names)
        except UnavailableWorkingDirectory as exc:
            check.update(status="unverifiable", reason="working_directory_unavailable", directory_status=exc.code)
            if is_local_path(exc.path):
                check["directory"] = exc.path
        except UnavailableInputs as exc:
            check.update(status="unverifiable", reason="snapshot_unavailable")
            files = [item for item in exc.issues if is_local_path(item["path"])]
            paths = sorted({item["path"] for item in files})
            if paths:
                check["paths"] = paths
                check["files"] = files
        except (OSError, WorkflowError, KeyError):
            check.update(status="unverifiable", reason="snapshot_unavailable")
    status = ("changed" if changed else "unverifiable" if any(c["status"] == "unverifiable" for c in checks)
              else "verified")
    return {"status": status, "tasks": checks}
