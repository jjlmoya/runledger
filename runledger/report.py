"""Render a shareable Markdown summary from a recorded execution."""

from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from .storage import show_run
from .attempts import display_attempts

_DIGEST = re.compile(r"[0-9a-f]{64}")


def _cell(value: Any) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return "—"
    text = "".join(" " if unicodedata.category(char).startswith("C") or char.isspace() else char
                   for char in str(value))
    text = html.escape(text, quote=False)
    return re.sub(r"([\\`*_{}\[\]|#])", r"\\\1", text)


def _digest(value: Any) -> str:
    return value if isinstance(value, str) and _DIGEST.fullmatch(value) else "—"


def _timestamp(value: Any) -> str:
    if isinstance(value, str):
        try:
            datetime.fromisoformat(value)
            return _cell(value)
        except ValueError:
            pass
    return "—"


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _files(lines: list[str], title: str, hashes: Any, modes: Any) -> None:
    hashes, modes = _mapping(hashes), _mapping(modes)
    if not hashes:
        return
    lines.extend(["", f"#### {title}", "", "| Ruta | SHA-256 | Permisos |", "| --- | --- | --- |"])
    for path, digest in sorted(hashes.items()):
        mode = modes.get(path)
        permissions = f"{mode:03o}" if type(mode) is int and 0 <= mode <= 0o777 else "—"
        lines.append(f"| {_cell(path)} | {_digest(digest)} | {permissions} |")


def render_report(identifier: str, root: str | Path = ".") -> str:
    """Render recorded metadata, excluding commands, environment values and logs."""
    record = show_run(identifier, root)
    workflow = _mapping(record.get("workflow"))
    jobs = record.get("jobs")
    lines = [
        "# Informe de ejecución de Runledger", "",
        f"- Ejecución: {_cell(record['id'])}",
        f"- Estado: {_cell(record['status'])}",
        f"- Inicio: {_timestamp(record.get('started_at'))}",
        f"- Fin: {_timestamp(record.get('finished_at'))}",
        f"- Tareas simultáneas máximas: {_cell(jobs if type(jobs) is int else None)}",
        f"- SHA-256 del flujo: {_digest(workflow.get('sha256'))}",
    ]
    selection = _mapping(record.get("selection"))
    paths = _mapping(selection.get("impact")).get("paths")
    if isinstance(paths, list):
        lines.extend(["", "## Selección por cambios", "", *[f"- {_cell(path)}" for path in paths]])
    lines.extend(["", "## Tareas", "", "| Tarea | Estado | Caché | Segundos | Código de salida |",
                  "| --- | --- | --- | --- | --- |"])
    for task in record["tasks"]:
        cache = _mapping(task.get("cache"))
        reason = cache.get("reason")
        reason = reason if isinstance(reason, str) and re.fullmatch(r"[a-z_]+", reason) else "—"
        elapsed = task.get("elapsed_seconds")
        elapsed = elapsed if type(elapsed) in (int, float) else None
        code = task.get("returncode")
        code = code if type(code) is int else None
        lines.append(f"| {_cell(task['name'])} | {_cell(task['status'])} | {reason} | {_cell(elapsed)} | {_cell(code)} |")

    for task in record["tasks"]:
        provenance = _mapping(task.get("provenance"))
        lines.extend(["", f"### {_cell(task['name'])}", "",
                      f"- Huella de tarea: {_digest(task.get('fingerprint'))}"])
        blocked = task.get("blocked_by")
        if isinstance(blocked, list) and blocked:
            lines.append("- Bloqueada por: " + ", ".join(_cell(name) for name in blocked))
        attempts = display_attempts(task.get("attempts"))
        if attempts:
            lines.extend(["", "#### Intentos", "", "| Número | Estado | Código | Segundos |",
                          "| --- | --- | --- | --- |"])
            for attempt in attempts:
                lines.append(f"| {attempt['number']} | {attempt['status']} | {_cell(attempt['returncode'])} | "
                             f"{_cell(attempt['elapsed_seconds'])} |")
        dependencies = _mapping(provenance.get("dependencies"))
        if dependencies:
            lines.extend(["", "#### Dependencias", "", "| Tarea | Huella |", "| --- | --- |"])
            for name, dependency in sorted(dependencies.items()):
                lines.append(f"| {_cell(name)} | {_digest(_mapping(dependency).get('fingerprint'))} |")
        _files(lines, "Entradas", provenance.get("inputs"), provenance.get("input_modes"))
        _files(lines, "Salidas", task.get("outputs"), task.get("output_modes"))
    return "\n".join(lines) + "\n"


def render_comparison(result: dict[str, Any]) -> str:
    """Render comparison metadata without including command or environment values."""
    workflow = result["workflow"]
    workflow_state = ("Sin datos suficientes" if not workflow["available"] else
                      "Modificado" if workflow["changed"] else "Sin cambios")
    lines = ["# Comparación de ejecuciones de Runledger", "",
             f"- Anterior: {_cell(result['before'])}",
             f"- Posterior: {_cell(result['after'])}",
             f"- Flujo: {workflow_state}",
             "- Campos de ejecución modificados: " +
             (", ".join(_cell(field) for field in result["run_fields"]) or "Ninguno"),
             "", "## Tareas", "",
             "| Tarea | Cambio | Anterior | Posterior | Campos modificados |",
             "| --- | --- | --- | --- | --- |"]
    for task in result["tasks"]:
        fields = ", ".join(_cell(field) for field in task["fields"]) or "—"
        lines.append(f"| {_cell(task['name'])} | {_cell(task['change'])} | "
                     f"{_cell(task['before_status'])} | {_cell(task['after_status'])} | {fields} |")
    for task in result["tasks"]:
        if not task["paths"] and not task.get("provenance_unavailable"):
            continue
        lines.extend(["", f"### {_cell(task['name'])}", ""])
        for field, paths in sorted(task["paths"].items()):
            lines.append(f"- {_cell(field)} · " + ", ".join(_cell(path) for path in paths))
        if task.get("provenance_unavailable"):
            lines.append("- Procedencia incompleta")
    return "\n".join(lines) + "\n"
