"""Compare recorded executions without exposing command or environment values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .attempts import display_attempts
from .diagnose import _failure_details, _failure_kind
from .model import WorkflowError
from .storage import show_run
from .timing import analyze_timing, compare_timing, task_time_budget, wall_time_budget

_MISSING = object()


def changed_tasks_only(comparison: dict[str, Any]) -> dict[str, Any]:
    """Hide confirmed unchanged tasks while retaining tasks with incomplete evidence.

    Timing and run-level fields still describe the complete comparison.
    """
    tasks = [task for task in comparison["tasks"] if task["change"] != "unchanged"]
    return {**comparison, "tasks": tasks,
            "task_filter": {"mode": "exclude_unchanged", "omitted": len(comparison["tasks"]) - len(tasks)}}


def compare_bundle_timing(source: str | Path, baseline: str | Path, *,
                          sha256: str | None = None, baseline_sha256: str | None = None,
                          max_regression_seconds: float | None = None,
                          max_task_regression_seconds: float | None = None) -> dict[str, Any]:
    """Compare verified portable timings and optionally enforce a wall-time budget."""
    from .bundle import bundle_timing

    before = bundle_timing(baseline, expected_sha256=baseline_sha256)
    after = bundle_timing(source, expected_sha256=sha256)
    comparison = compare_timing(before["timing"], after["timing"])
    budget = wall_time_budget(before["timing"], after["timing"],
                              0 if max_regression_seconds is None else max_regression_seconds)
    if before["workflow_file"] != after["workflow_file"]:
        budget.update(status="unavailable", reason="different_workflows")
    after["comparison"] = comparison
    after["timing_comparability"] = {"comparable": budget["reason"] is None, "reason": budget["reason"]}
    if max_regression_seconds is not None:
        after["budget"] = budget
    if max_task_regression_seconds is not None:
        task_budget = task_time_budget(before["timing"], after["timing"], max_task_regression_seconds)
        if before["workflow_file"] != after["workflow_file"]:
            task_budget.update(status="unavailable", reason="different_workflows", tasks=[])
        after["task_budget"] = task_budget
    return after


def _changed_keys(before: Any, after: Any) -> list[str]:
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    return sorted(key for key in before.keys() | after.keys()
                  if before.get(key, _MISSING) != after.get(key, _MISSING))


def _tasks(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    tasks = {}
    for task in record["tasks"]:
        name = task["name"]
        if name in tasks:
            raise WorkflowError(f"Tarea duplicada en el registro: {name}")
        tasks[name] = task
    # A failed or interrupted run may stop before recording every planned task.
    # Keep those tasks in the comparison so they are not reported as added or
    # removed when they subsequently run. Older records may have no plan.
    planned = record.get("planned_tasks")
    if planned is not None:
        if (not isinstance(planned, list) or not all(isinstance(name, str) for name in planned)
                or len(set(planned)) != len(planned) or not tasks.keys() <= set(planned)):
            raise WorkflowError("El plan de tareas registrado no es válido")
        for name in planned:
            if name not in tasks:
                tasks[name] = {"name": name, "status": "not_recorded", "fingerprint": None,
                               "outputs": {}, "output_modes": {}}
    return tasks


def _outcome(task: dict[str, Any]) -> dict[str, Any]:
    """Compare execution outcomes without timing noise, logs or raw errors."""
    code = task.get("returncode")
    result: dict[str, Any] = {"returncode": code if type(code) is int and -(2 ** 31) <= code < 2 ** 32 else None}
    if task.get("status") == "failed":
        kind = _failure_kind(task)
        result["failure_kind"] = kind
        fields = _failure_details(task, kind).get("fields")
        if fields:
            result["snapshot_changes"] = fields
    result["attempts"] = [{key: attempt[key] for key in ("number", "status", "returncode")}
                          for attempt in display_attempts(task.get("attempts"))]
    return result


def compare_runs(before_id: str, after_id: str, root: str | Path = ".") -> dict[str, Any]:
    before, after = show_run(before_id, root), show_run(after_id, root)
    left, right = _tasks(before), _tasks(after)
    tasks = []
    for name in sorted(left.keys() | right.keys()):
        old, new = left.get(name), right.get(name)
        item: dict[str, Any] = {
            "name": name, "before_status": old.get("status") if old else None,
            "after_status": new.get("status") if new else None,
            "fields": [], "paths": {},
        }
        if old is None or new is None:
            item["change"] = "added" if old is None else "removed"
            tasks.append(item)
            continue

        fields = []
        for field in ("status", "fingerprint", "outputs", "output_modes", "blocked_by"):
            if old.get(field, _MISSING) != new.get(field, _MISSING):
                fields.append(field)
        old_outcome, new_outcome = _outcome(old), _outcome(new)
        outcome_fields = _changed_keys(old_outcome, new_outcome)
        if outcome_fields:
            fields.extend(outcome_fields)
            item["outcomes"] = {"before": {key: old_outcome.get(key) for key in outcome_fields},
                                "after": {key: new_outcome.get(key) for key in outcome_fields}}
        for field in ("outputs", "output_modes"):
            paths = _changed_keys(old.get(field), new.get(field))
            if paths:
                item["paths"][field] = paths

        old_prov, new_prov = old.get("provenance"), new.get("provenance")
        unavailable = [side for side, value in (("before", old_prov), ("after", new_prov))
                       if not isinstance(value, dict)]
        if unavailable:
            item["provenance_unavailable"] = unavailable
        else:
            for field in sorted(old_prov.keys() | new_prov.keys()):
                if old_prov.get(field, _MISSING) != new_prov.get(field, _MISSING):
                    fields.append("environment" if field.startswith("environment_") else field)
                    if field in ("inputs", "input_modes", "dependencies"):
                        paths = _changed_keys(old_prov.get(field), new_prov.get(field))
                        if paths:
                            item["paths"][field] = paths
        item["fields"] = sorted(set(fields))
        item["change"] = "changed" if fields else ("unknown" if unavailable else "unchanged")
        tasks.append(item)

    workflow = {
        "available": isinstance(before.get("workflow"), dict) and isinstance(after.get("workflow"), dict),
    }
    if workflow["available"]:
        workflow["changed"] = before["workflow"] != after["workflow"]
    try:
        timing = compare_timing(analyze_timing(before), analyze_timing(after))
    except WorkflowError:
        timing = None
    return {
        "before": before["id"], "after": after["id"], "workflow": workflow,
        "run_fields": [field for field in ("status", "targets", "jobs", "options", "selection")
                       if before.get(field, _MISSING) != after.get(field, _MISSING)],
        "tasks": tasks, "timing": timing,
    }


def compare_bundles(before_path: str | Path, after_path: str | Path, *,
                    before_sha256: str | None = None, after_sha256: str | None = None) -> dict[str, Any]:
    """Compare verified portable summaries without a local run ledger."""
    from .bundle import inspect_bundle, summary_timing
    from .portable_outcomes import with_outcomes

    before = inspect_bundle(before_path, expected_sha256=before_sha256)["summary"]
    after = inspect_bundle(after_path, expected_sha256=after_sha256)["summary"]
    before_timing, after_timing = summary_timing(before), summary_timing(after)
    timing = None
    reason = "missing_timing_context"
    if before_timing is not None and after_timing is not None:
        timing = compare_timing(before_timing["timing"], after_timing["timing"])
        if before_timing["workflow_file"] != after_timing["workflow_file"]:
            reason = "different_workflows"
        else:
            reason = wall_time_budget(before_timing["timing"], after_timing["timing"], 0)["reason"]
    has_outcomes = before["schema_version"] >= 6 and after["schema_version"] >= 6
    run_fields = [field for field in ("status", "jobs", "planned_tasks") if before[field] != after[field]]
    context_changes = {}
    context_values = {}
    # Timing context also records the workflow filename, dependency graph and
    # execution options. Compare only when both bundles contain that context.
    before_context, after_context = before.get("timing_context"), after.get("timing_context")
    if isinstance(before_context, dict) and isinstance(after_context, dict):
        for field, label in (("workflow_file", "workflow_file"), ("dependencies", "task_dependencies"),
                             ("options", "options")):
            if before_context.get(field, _MISSING) != after_context.get(field, _MISSING):
                run_fields.append(label)
                if field == "workflow_file":
                    context_values[label] = {"before": before_context[field], "after": after_context[field]}
                else:
                    old_values, new_values = before_context[field], after_context[field]
                    keys = _changed_keys(old_values, new_values)
                    context_changes[label] = keys
                    context_values[label] = {key: {"before": old_values.get(key), "after": new_values.get(key)}
                                             for key in keys}
    left = _tasks(with_outcomes(before) if has_outcomes else before)
    right = _tasks(with_outcomes(after) if has_outcomes else after)
    tasks = []
    for name in sorted(left.keys() | right.keys()):
        old, new = left.get(name), right.get(name)
        item: dict[str, Any] = {
            "name": name, "before_status": old.get("status") if old else None,
            "after_status": new.get("status") if new else None, "fields": [], "paths": {},
        }
        if old is None or new is None:
            item["change"] = "added" if old is None else "removed"
        else:
            item["fields"] = [field for field in ("status", "fingerprint", "outputs", "output_modes")
                              if old[field] != new[field]]
            if has_outcomes:
                if old.get("blocked_by") != new.get("blocked_by"):
                    item["fields"].append("blocked_by")
                old_outcome, new_outcome = _outcome(old), _outcome(new)
                outcome_fields = _changed_keys(old_outcome, new_outcome)
                if outcome_fields:
                    item["fields"].extend(outcome_fields)
                    item["outcomes"] = {"before": {key: old_outcome.get(key) for key in outcome_fields},
                                        "after": {key: new_outcome.get(key) for key in outcome_fields}}
            for field in ("outputs", "output_modes"):
                paths = _changed_keys(old[field], new[field])
                if paths:
                    item["paths"][field] = paths
            item["provenance_unavailable"] = ["before", "after"]
            item["change"] = "changed" if item["fields"] else "unknown"
        tasks.append(item)
    return {
        "before": before["id"], "after": after["id"], "workflow": {"available": False},
        "run_fields": run_fields,
        **({"context_changes": context_changes} if context_changes else {}),
        **({"context_values": context_values} if context_values else {}),
        "tasks": tasks, "timing": timing,
        "timing_comparability": {"comparable": reason is None, "reason": reason},
    }
