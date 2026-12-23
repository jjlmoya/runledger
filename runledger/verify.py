"""Compare current output files with a recorded run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .fingerprint import digest_file
from .model import Workflow, WorkflowError
from .storage import show_run


def verify_run(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    record = show_run(identifier, root)
    workflow = Workflow(Path(root).resolve(), {})
    files = []
    for task in record["tasks"]:
        if task["status"] not in ("succeeded", "cached", "restored", "resumed"):
            continue
        for name, expected in task["outputs"].items():
            item = {"task": task["name"], "path": name, "expected": expected, "actual": None}
            try:
                path = workflow.path(name)
                if not path.is_file():
                    item["status"] = "missing"
                else:
                    item["actual"] = digest_file(path)
                    item["status"] = "match" if item["actual"] == expected else "changed"
                    modes = task.get("output_modes") or {}
                    if name in modes:
                        item["expected_mode"] = modes[name]
                        item["actual_mode"] = path.stat().st_mode & 0o777
                        if item["actual_mode"] != item["expected_mode"]:
                            item["status"] = "changed"
            except (OSError, WorkflowError) as exc:
                item.update(status="unreadable", error=str(exc))
            files.append(item)

    if record["status"] != "succeeded":
        status = "incomplete"
    elif not files:
        status = "no_outputs"
    elif any(item["status"] != "match" for item in files):
        status = "changed"
    else:
        status = "verified"
    return {"run_id": record["id"], "status": status, "files": files}
