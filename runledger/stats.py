"""Summarize comparable historical runs without mixing cache conditions."""

from __future__ import annotations

import math
import re
from pathlib import Path
from statistics import median
from typing import Any

from .model import WorkflowError
from .storage import history
from .timing import analyze_timing


def _distribution(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {"min": ordered[0], "median": round(median(ordered), 6),
            "p95": ordered[math.ceil(0.95 * len(ordered)) - 1], "max": ordered[-1]}


def summarize_runs(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Group successful, fully measured runs by workflow and execution conditions."""
    groups: dict[tuple, list[tuple[dict, dict]]] = {}
    skipped: dict[str, int] = {}
    for record in records:
        reason = None
        workflow = record.get("workflow")
        options = record.get("options")
        jobs = record.get("jobs")
        if record.get("status") != "succeeded":
            reason = "not_succeeded"
        elif (not isinstance(workflow, dict) or not isinstance(workflow.get("sha256"), str)
              or not re.fullmatch(r"[0-9a-f]{64}", workflow["sha256"])
              or not isinstance(workflow.get("file"), str) or not isinstance(options, dict)
              or type(jobs) is not int or jobs < 1):
            reason = "missing_conditions"
        else:
            try:
                timing = analyze_timing(record)
            except WorkflowError:
                timing = None
            if not timing or not timing["complete"] or timing["wall_seconds"] is None:
                reason = "incomplete_measurements"
            elif timing["execution_conditions"] is None:
                reason = "missing_conditions"
            elif any(task["status"] not in ("succeeded", "cached", "restored", "resumed") for task in timing["tasks"]):
                reason = "incomplete_measurements"
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        outcomes = tuple(sorted((task["name"], task["status"]) for task in timing["tasks"]))
        key = (workflow["file"], workflow["sha256"], jobs, options["use_cache"], options["restore"],
               options["keep_going"], timing["execution_conditions"]["resume"],
               tuple(timing["execution_conditions"].get("force", [])),
               timing["execution_conditions"].get("run_timeout"), outcomes)
        groups.setdefault(key, []).append((record, timing))

    results = []
    for key, samples in groups.items():
        file, sha256, jobs, use_cache, restore, keep_going, resume, force, run_timeout, outcomes = key
        durations = [{task["name"]: task["seconds"] for task in timing["tasks"]} for _, timing in samples]
        results.append({
            "workflow": {"file": file, "sha256": sha256}, "jobs": jobs,
            "options": {"use_cache": use_cache, "restore": restore, "keep_going": keep_going, "resume": resume,
                        **({"force": list(force)} if force else {}),
                        **({"run_timeout": run_timeout} if run_timeout is not None else {})},
            "task_statuses": dict(outcomes), "run_ids": [record["id"] for record, _ in samples],
            "count": len(samples), "wall_seconds": _distribution([t["wall_seconds"] for _, t in samples]),
            "critical_path_seconds": _distribution([t["critical_path_seconds"] for _, t in samples]),
            "tasks": {name: _distribution([row[name] for row in durations]) for name, _ in outcomes},
        })
    return {"examined": len(records), "skipped": skipped, "groups": results}


def run_stats(root: str | Path = ".", *, limit: int = 50) -> dict[str, Any]:
    if type(limit) is not int or limit < 1:
        raise WorkflowError("El límite debe ser un entero positivo")
    return summarize_runs(history(root)[:limit])
