"""Render a recorded run for a terminal reader in English."""

from __future__ import annotations

from typing import Any

from .attempts import display_attempts
from .control import interruption_description
from .executable import executable_label


_FAILURES = {
    "exit_code": "Command failed", "timeout": "Task time limit reached",
    "task_deadline": "Total task time limit reached", "snapshot_changed": "Inputs changed during the task",
    "missing_environment": "Required environment variable missing", "unavailable_file": "File unavailable",
    "unavailable_executable": "Executable unavailable",
    "unmatched_input_globs": "Required input patterns matched no files",
    "unavailable_working_directory": "Working directory unavailable",
    "os_error": "System error", "task_error": "Task error",
}
_CACHE = {
    "hit": "Reused verified result", "resumed": "Reused from the previous run",
    "forced": "Ignored by request", "disabled": "Disabled for this task",
    "missing_entry": "No cached result", "invalid_entry": "Invalid cache entry",
    "unreadable_entry": "Cache entry could not be read", "missing_outputs": "Outputs missing",
    "changed_outputs": "Outputs changed", "unreadable_outputs": "Outputs could not be read",
    "restored": "Restored saved outputs", "artifact_unavailable": "Saved artifact unavailable",
}


def render_run_summary(record: dict[str, Any], *, explain: bool = False) -> str:
    """Format the human summary without changing JSON or event output."""
    lines = [f"{record.get('id') or '—'}  {record['status']}"]
    if record["status"] == "no_tasks":
        lines = ["No affected tasks"]
    reason = interruption_description(record.get("interruption"), "en")
    if reason:
        lines.append("  Run interruption · " + reason)
    for name, paths in record.get("changed_outputs", {}).items():
        lines.append(f"    {name}: " + ", ".join(paths))
    for task in record.get("fingerprint_checks", []):
        lines.append(f"    {task['name']}: {task['status']}")
        for key, label in (("paths", "Inputs"), ("patterns", "Unmatched patterns"), ("variables", "Missing variables"), ("dependencies", "Dependencies")):
            if task.get(key):
                lines.append(f"      {label}: " + ", ".join(task[key]))
        if task.get("directory_status"):
            lines.append("      Working directory unavailable" + (": " + task["directory"] if task.get("directory") else ""))
        if task.get("executable_unavailable"):
            lines.append("      Executable unavailable" + (": " + task["executable"] if task.get("executable") else ""))
    selection = record.get("selection")
    if explain and selection:
        impact = selection["impact"]
        lines.append("  Change selection: " + ", ".join(impact["paths"]))
        if impact["unmatched"]:
            lines.append("  No matching task: " + ", ".join(impact["unmatched"]))
    for task in record["tasks"]:
        lines.append(f"  {task['name']}: {task['status']}")
        for attempt in display_attempts(task.get("attempts")):
            code = f" (exit {attempt['returncode']})" if attempt["returncode"] is not None else ""
            lines.append(f"    Attempt {attempt['number']}: {attempt['status']}{code}")
        if explain and isinstance(task.get("cache"), dict):
            decision = task["cache"]
            paths = ", ".join(decision.get("paths", []))
            reason = _CACHE.get(decision["reason"], decision["reason"])
            lines.append(f"    Cache: {reason}" + (f" ({paths})" if paths else ""))
        if task.get("failure_kind"):
            lines.append("    " + _FAILURES.get(task["failure_kind"], "Task error"))
            if task.get("returncode") is not None:
                lines.append(f"    Exit code: {task['returncode']}")
            if task["failure_kind"] in ("os_error", "task_error") and task.get("error"):
                lines.append("    Details: " + task["error"])
        details = task.get("failure_details") or {}
        name = details.get("executable")
        if (task.get("failure_kind") == "unavailable_executable" and isinstance(name, str)
                and executable_label(name) == name):
            lines.append("    Executable: " + name)
        if details.get("variables"):
            lines.append("    Missing variables: " + ", ".join(details["variables"]))
        if details.get("patterns"):
            lines.append("    Unmatched patterns: " + ", ".join(details["patterns"]))
        if details.get("directory_status") in ("missing", "not_directory"):
            label = "Missing working directory" if details["directory_status"] == "missing" else "Not a working directory"
            lines.append("    " + label + (": " + details["directory"] if details.get("directory") else ""))
        for item in details.get("files", []):
            lines.append("    " + ("Missing file" if item["code"] == "input_missing" else "Not a file") + ": " + item["path"])
        if task.get("blocked_by"):
            lines.append("    Blocked by: " + ", ".join(task["blocked_by"]))
        if task.get("snapshot_changes"):
            lines.append("    Changed fields: " + ", ".join(task["snapshot_changes"]))
        if task.get("snapshot_paths"):
            lines.append("    Changed inputs: " + ", ".join(task["snapshot_paths"]))
        for name, paths in (task.get("snapshot_dependencies") or {}).items():
            lines.append(f"    Changed dependency {name}: " + ", ".join(paths))
    return "\n".join(lines) + "\n"
