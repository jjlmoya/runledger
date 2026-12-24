"""Compare current output files with a recorded run."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from .fingerprint import digest_file
from .model import Workflow, WorkflowError
from .storage import show_run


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


def verify_run(identifier: str, root: str | Path = ".", *, inputs: bool = False) -> dict[str, Any]:
    record = show_run(identifier, root)
    workflow = Workflow(Path(root).resolve(), {})
    files = []
    input_files = []
    unavailable = []
    for task in record["tasks"]:
        if task["status"] not in ("succeeded", "cached", "restored", "resumed"):
            continue
        for name, expected in task["outputs"].items():
            files.append(_check_file(workflow, task["name"], name, expected, task.get("output_modes") or {}))
        if inputs:
            provenance = task.get("provenance")
            hashes = provenance.get("inputs") if isinstance(provenance, dict) else None
            modes = provenance.get("input_modes") if isinstance(provenance, dict) else None
            if (not isinstance(hashes, dict) or not isinstance(modes, dict) or set(hashes) != set(modes)
                    or any(not isinstance(name, str) or not name or "\0" in name
                           or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                           for name, digest in hashes.items())
                    or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())):
                unavailable.append(task["name"])
                continue
            for name, expected in hashes.items():
                input_files.append(_check_file(workflow, task["name"], name, expected, modes))

    if record["status"] != "succeeded":
        status = "incomplete"
    elif any(item["status"] != "match" for item in files + input_files):
        status = "changed"
    elif unavailable:
        status = "unverifiable"
    elif not files:
        status = "no_outputs"
    else:
        status = "verified"
    result = {"run_id": record["id"], "status": status, "files": files}
    if inputs:
        result.update(inputs=input_files, unavailable_inputs=unavailable)
    return result
