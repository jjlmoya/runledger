"""Compare current output files with a recorded run."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from .fingerprint import digest_file, input_link_fingerprints
from .model import Workflow, WorkflowError, is_local_path, load_workflow
from .patterns import expand_patterns, valid_pattern
from .python_inputs import entry_module, local_python_inputs
from .reproducibility import check_reproducibility
from .storage import declared_outputs_match, show_run


def _check_file(workflow: Workflow, task: str, name: str, expected: str,
                modes: dict[str, int]) -> dict[str, Any]:
    item = {"task": task, "path": name, "expected": expected, "actual": None}
    try:
        path = workflow.path(name)
        if not path.is_file():
            item["status"] = "missing"
        else:
            item["actual"] = digest_file(path)
            item["status"] = "match" if item["actual"] == expected else "changed"
            if name in modes:
                item["expected_mode"] = modes[name]
                item["actual_mode"] = path.stat().st_mode & 0o777
                if item["actual_mode"] != item["expected_mode"]:
                    item["status"] = "changed"
    except (OSError, WorkflowError) as exc:
        item.update(status="unreadable", error=str(exc))
    return item


def verify_run(identifier: str, root: str | Path = ".", *, inputs: bool = False,
               workflow_file: str | Path | None = None) -> dict[str, Any]:
    record = show_run(identifier, root)
    workflow = Workflow(Path(root).resolve(), {})
    reproducibility = None
    if workflow_file is not None:
        current = load_workflow(workflow_file)
        if current.root != workflow.root:
            raise WorkflowError("El flujo debe estar en el directorio raíz de la ejecución")
        inputs = True
        reproducibility = (check_reproducibility(record, current) if record["status"] == "succeeded" else
                           {"status": "unverifiable", "reason": "incomplete_run", "tasks": []})
    files = []
    input_files = []
    unavailable = []
    glob_changes = []
    python_changes = []
    record_issues = []
    if record["status"] == "succeeded":
        names = [task["name"] for task in record["tasks"]]
        if not names or len(set(names)) != len(names):
            record_issues.append({"code": "invalid_tasks"})
        if "planned_tasks" in record:
            planned = record["planned_tasks"]
            if (not isinstance(planned, list) or not all(isinstance(name, str) for name in planned)
                    or len(set(planned)) != len(planned) or set(planned) != set(names)):
                record_issues.append({"code": "plan_mismatch"})
        for task in record["tasks"]:
            if task["status"] not in ("succeeded", "cached", "restored", "resumed"):
                record_issues.append({"code": "invalid_task_status", "task": task["name"]})
            elif not declared_outputs_match(task):
                record_issues.append({"code": "output_mismatch", "task": task["name"]})
    for task in record["tasks"]:
        if task["status"] not in ("succeeded", "cached", "restored", "resumed"):
            continue
        for name, expected in task["outputs"].items():
            files.append(_check_file(workflow, task["name"], name, expected, task.get("output_modes") or {}))
        if inputs:
            provenance = task.get("provenance")
            hashes = provenance.get("inputs") if isinstance(provenance, dict) else None
            modes = provenance.get("input_modes") if isinstance(provenance, dict) else None
            links = provenance.get("input_links") if isinstance(provenance, dict) else None
            if (not isinstance(hashes, dict) or not isinstance(modes, dict) or set(hashes) != set(modes)
                    or any(not isinstance(name, str) or not name or "\0" in name
                           or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                           for name, digest in hashes.items())
                    or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())
                    or ("input_links" in provenance and (not isinstance(links, dict) or not set(links) <= set(hashes)
                        or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                               for value in links.values())))):
                unavailable.append(task["name"])
                continue
            if links is None and hashes:
                # Older records did not capture whether an input was a link.
                unavailable.append(task["name"])
            for name, expected in hashes.items():
                item = _check_file(workflow, task["name"], name, expected, modes)
                if item["status"] in ("match", "changed"):
                    try:
                        actual_link = input_link_fingerprints(workflow, (name,)).get(name)
                        if links is not None and actual_link != links.get(name):
                            item.update(status="changed", expected_link_sha256=links.get(name),
                                        actual_link_sha256=actual_link)
                    except (OSError, WorkflowError):
                        item["status"] = "unreadable"
                input_files.append(item)
            if any(key in provenance for key in ("python_imports", "python_inputs", "python_roots")):
                script, recorded, roots = (provenance.get("python_imports"), provenance.get("python_inputs"),
                                           provenance.get("python_roots"))
                if (not isinstance(script, str) or script not in hashes or not isinstance(recorded, list)
                        or not all(isinstance(path, str) and path in hashes for path in recorded)
                        or len(set(recorded)) != len(recorded) or not isinstance(roots, list) or not roots
                        or not all(path == "." or is_local_path(path) for path in roots)):
                    unavailable.append(task["name"])
                    continue
                try:
                    for path in roots:
                        if path != ".":
                            workflow.path(path)
                    current = set(local_python_inputs(workflow, script, roots=roots,
                                                      module=entry_module(provenance.get("argv"), script)))
                except (OSError, WorkflowError):
                    unavailable.append(task["name"])
                    continue
                if current != set(recorded):
                    added = sorted(current - set(recorded))
                    python_changes.append({"task": task["name"], "added": added,
                                           "removed": sorted(set(recorded) - current)})
                    input_files.extend({"task": task["name"], "path": path, "status": "added",
                                        "expected": None, "actual": None} for path in added)
            if any(key in provenance for key in ("input_globs", "glob_inputs", "input_excludes")):
                patterns, recorded = provenance.get("input_globs"), provenance.get("glob_inputs")
                excludes = provenance.get("input_excludes", [])
                if (not isinstance(patterns, list) or not all(isinstance(p, str) and valid_pattern(p) for p in patterns)
                        or not isinstance(excludes, list) or not all(isinstance(p, str) and valid_pattern(p) for p in excludes)
                        or not isinstance(recorded, list) or not all(isinstance(p, str) and p in hashes for p in recorded)):
                    unavailable.append(task["name"])
                    continue
                try:
                    current = set(expand_patterns(workflow, patterns, excludes))
                except (OSError, WorkflowError):
                    unavailable.append(task["name"])
                    continue
                if current != set(recorded):
                    added = sorted(current - set(recorded))
                    glob_changes.append({"task": task["name"], "added": added,
                                         "removed": sorted(set(recorded) - current)})
                    input_files.extend({"task": task["name"], "path": path, "status": "added",
                                        "expected": None, "actual": None} for path in added)

    if record["status"] != "succeeded":
        status = "incomplete"
    elif record_issues:
        status = "unverifiable"
    elif (glob_changes or python_changes or any(item["status"] != "match" for item in files + input_files)
          or (reproducibility and reproducibility["status"] == "changed")):
        status = "changed"
    elif unavailable or (reproducibility and reproducibility["status"] == "unverifiable"):
        status = "unverifiable"
    elif not files:
        status = "no_outputs"
    else:
        status = "verified"
    result = {"run_id": record["id"], "status": status, "files": files}
    if reproducibility is not None:
        result["reproducibility"] = reproducibility
    if record_issues:
        result["record_issues"] = record_issues
    if inputs:
        result.update(inputs=input_files, unavailable_inputs=unavailable)
        if glob_changes:
            result["input_glob_changes"] = glob_changes
        if python_changes:
            result["python_input_changes"] = python_changes
    return result
