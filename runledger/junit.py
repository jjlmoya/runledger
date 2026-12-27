"""Export recorded task outcomes as a JUnit-style XML test report."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .model import WorkflowError
from .storage import show_run


def _seconds(value: Any) -> str:
    try:
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            return f"{value:.6f}"
    except OverflowError:
        pass
    return "0"


def _xml_text(value: str) -> str:
    # XML 1.0 excludes most control characters and surrogate code points.
    return "".join(char if (char in "\t\n\r" or 0x20 <= ord(char) <= 0xD7FF
                            or 0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF)
                   else "\uFFFD" for char in value)


def render_junit_record(record: dict[str, Any]) -> str:
    """Render task results without commands, environment values or console logs."""
    status = record.get("status")
    if status == "running":
        raise WorkflowError("Espera a que termine la ejecución antes de exportar JUnit")
    if status not in ("succeeded", "failed", "interrupted"):
        raise WorkflowError("El estado de ejecución no es válido para JUnit")
    tasks = record.get("tasks", [])
    if not isinstance(tasks, list) or any(not isinstance(task, dict) or not isinstance(task.get("name"), str)
                                          or not task["name"] for task in tasks):
        raise WorkflowError("La lista de tareas no es válida para JUnit")
    by_name = {task["name"]: task for task in tasks}
    order = record.get("planned_tasks", list(by_name))
    if (not isinstance(order, list) or any(not isinstance(name, str) or not name for name in order)
            or len(set(order)) != len(order) or len(by_name) != len(tasks) or not set(by_name) <= set(order)):
        raise WorkflowError("La lista de tareas no es válida para JUnit")

    counts = {"tests": str(len(order)), "failures": "0", "errors": "0", "skipped": "0"}
    totals = {"failures": 0, "errors": 0, "skipped": 0}
    suite = ET.Element("testsuite", {"name": "Runledger"})
    properties = ET.SubElement(suite, "properties")
    identifier = record.get("id")
    if isinstance(identifier, str) and re.fullmatch(r"[0-9a-f]{32}", identifier):
        ET.SubElement(properties, "property", {"name": "run_id", "value": identifier})
    if status in ("succeeded", "failed", "interrupted"):
        ET.SubElement(properties, "property", {"name": "run_status", "value": status})

    for name in order:
        task = by_name.get(name, {})
        outcome = task.get("status")
        case = ET.SubElement(suite, "testcase", {"classname": "runledger", "name": _xml_text(name),
                                                "time": _seconds(task.get("elapsed_seconds"))})
        if outcome in ("succeeded", "cached", "restored", "resumed"):
            continue
        if outcome == "failed":
            totals["failures"] += 1
            ET.SubElement(case, "failure", {"message": "Task failed", "type": "task_failure"})
        elif outcome == "skipped" or (not task and status in ("failed", "interrupted")):
            totals["skipped"] += 1
            ET.SubElement(case, "skipped", {"message": "Task was not run"})
        else:
            totals["errors"] += 1
            message = "Task interrupted" if outcome == "interrupted" else "Task result unavailable"
            ET.SubElement(case, "error", {"message": message, "type": "task_error"})
    if (status != "succeeded" and not (totals["failures"] or totals["errors"])) or (
            status == "succeeded" and (totals["skipped"] or not order)):
        counts["tests"] = str(len(order) + 1)
        totals["errors"] += 1
        case = ET.SubElement(suite, "testcase", {"classname": "runledger", "name": "__run__", "time": "0"})
        ET.SubElement(case, "error", {"message": "Run did not complete successfully" if status != "succeeded"
                                     else "Inconsistent run result", "type": "run_error"})
    counts.update({key: str(value) for key, value in totals.items()})
    suite.attrib.update(counts)
    root = ET.Element("testsuites", counts)
    root.append(suite)
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def render_junit(identifier: str, root: str | Path = ".") -> str:
    return render_junit_record(show_run(identifier, root))
