"""Render a shareable Markdown summary from a recorded execution."""

from __future__ import annotations

import html
import math
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from .storage import show_run
from .attempts import display_attempts
from .control import interruption_description
from .graph import render_run_mermaid

_DIGEST = re.compile(r"[0-9a-f]{64}")

_ENGLISH = {
    "Grafo de ejecución": "Execution graph", "Grafo no disponible": "Graph unavailable",
    "Ruta": "Path", "Permisos": "Permissions",
    "Informe de ejecución de Runledger": "Runledger execution report",
    "Ejecución": "Run", "Estado": "Status", "Inicio": "Started", "Fin": "Finished",
    "Motivo de interrupción": "Interruption reason",
    "Tareas simultáneas máximas": "Maximum concurrent tasks", "SHA-256 del flujo": "Workflow SHA-256",
    "Selección por cambios": "Change-based selection", "Tareas": "Tasks", "Tarea": "Task",
    "Caché": "Cache", "Segundos": "Seconds", "Código de salida": "Exit code",
    "Huella de tarea": "Task fingerprint", "Bloqueada por": "Blocked by",
    "Intentos": "Attempts", "Número": "Number", "Código": "Exit code",
    "Dependencias": "Dependencies", "Huella": "Fingerprint", "Entradas": "Inputs", "Salidas": "Outputs",
    "Comparación de ejecuciones de Runledger": "Runledger run comparison",
    "Sin datos suficientes": "Insufficient data", "Modificado": "Changed", "Sin cambios": "Unchanged",
    "Anterior": "Before", "Posterior": "After", "Flujo": "Workflow",
    "Campos de ejecución modificados": "Changed run fields", "Ninguno": "None",
    "Cambio": "Change", "Campos modificados": "Changed fields",
    "Procedencia incompleta": "Incomplete provenance",
    "Tareas sin cambios ocultas": "Unchanged tasks hidden",
    "Cambios de duración": "Timing changes", "Tiempo total": "Wall time",
    "Ruta crítica": "Critical path", "Duración de tareas": "Task durations",
    "Segundos anteriores": "Before seconds", "Segundos posteriores": "After seconds",
    "Diferencia en segundos": "Delta seconds",
    "Condiciones de tiempo no comparables": "Timing conditions are not comparable",
    "Tiempos históricos de Runledger": "Runledger historical timings", "Muestras": "Samples",
    "Ejecuciones": "Runs", "Trabajadores": "Workers", "Mínimo": "Minimum", "Mediana": "Median",
    "Máximo": "Maximum", "Omitidas": "Skipped", "Sin mediciones comparables": "No comparable measurements",
    "Restauración": "Restore", "Continuar tras fallos": "Keep going", "Sí": "Yes", "No": "No",
    "Reanudación": "Resume",
    "Tareas forzadas": "Forced tasks",
    "Límite global": "Run time limit",
    "Duraciones en segundos": "Durations in seconds",
    "Comparación de definiciones de Runledger": "Runledger workflow definition comparison",
    "Plan anterior": "Previous plan", "Plan posterior": "Later plan",
    "Afectadas antes": "Affected before", "Afectadas después": "Affected after",
}


def _translator(language: str):
    if language not in ("es", "en"):
        raise ValueError("Unsupported report language")
    return (lambda value: _ENGLISH[value]) if language == "en" else (lambda value: value)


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


def _duration(value: Any, *, signed: bool = False) -> str:
    if type(value) not in (int, float):
        return "—"
    try:
        if math.isfinite(value):
            return format(value, "+g" if signed else "g")
    except OverflowError:
        pass
    return "—"


def _files(lines: list[str], title: str, hashes: Any, modes: Any, t) -> None:
    hashes, modes = _mapping(hashes), _mapping(modes)
    if not hashes:
        return
    lines.extend(["", f"#### {t(title)}", "", f"| {t('Ruta')} | SHA-256 | {t('Permisos')} |", "| --- | --- | --- |"])
    for path, digest in sorted(hashes.items()):
        mode = modes.get(path)
        permissions = f"{mode:03o}" if type(mode) is int and 0 <= mode <= 0o777 else "—"
        lines.append(f"| {_cell(path)} | {_digest(digest)} | {permissions} |")


def render_report(identifier: str, root: str | Path = ".", *, language: str = "es", include_graph: bool = False) -> str:
    """Render recorded metadata, excluding commands, environment values and logs."""
    t = _translator(language)
    record = show_run(identifier, root)
    workflow = _mapping(record.get("workflow"))
    jobs = record.get("jobs")
    lines = [
        f"# {t('Informe de ejecución de Runledger')}", "",
        f"- {t('Ejecución')}: {_cell(record['id'])}",
        f"- {t('Estado')}: {_cell(record['status'])}",
        f"- {t('Inicio')}: {_timestamp(record.get('started_at'))}",
        f"- {t('Fin')}: {_timestamp(record.get('finished_at'))}",
        f"- {t('Tareas simultáneas máximas')}: {_cell(jobs if type(jobs) is int else None)}",
        f"- {t('SHA-256 del flujo')}: {_digest(workflow.get('sha256'))}",
    ]
    interruption = interruption_description(record.get("interruption"), language) if record.get("status") == "interrupted" else None
    if interruption:
        lines.append(f"- {t('Motivo de interrupción')}: {interruption}")
    selection = _mapping(record.get("selection"))
    paths = _mapping(selection.get("impact")).get("paths")
    if isinstance(paths, list):
        lines.extend(["", f"## {t('Selección por cambios')}", "", *[f"- {_cell(path)}" for path in paths]])
    if include_graph:
        graph = render_run_mermaid(record, language=language)
        lines.extend(["", f"## {t('Grafo de ejecución')}", ""])
        if graph is None:
            lines.append(t("Grafo no disponible"))
        else:
            lines.extend(["```mermaid", graph.rstrip("\n"), "```"])
    lines.extend(["", f"## {t('Tareas')}", "", f"| {t('Tarea')} | {t('Estado')} | {t('Caché')} | {t('Segundos')} | {t('Código de salida')} |",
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
                      f"- {t('Huella de tarea')}: {_digest(task.get('fingerprint'))}"])
        blocked = task.get("blocked_by")
        if isinstance(blocked, list) and blocked:
            lines.append(f"- {t('Bloqueada por')}: " + ", ".join(_cell(name) for name in blocked))
        attempts = display_attempts(task.get("attempts"))
        if attempts:
            lines.extend(["", f"#### {t('Intentos')}", "", f"| {t('Número')} | {t('Estado')} | {t('Código')} | {t('Segundos')} |",
                          "| --- | --- | --- | --- |"])
            for attempt in attempts:
                lines.append(f"| {attempt['number']} | {attempt['status']} | {_cell(attempt['returncode'])} | "
                             f"{_cell(attempt['elapsed_seconds'])} |")
        dependencies = _mapping(provenance.get("dependencies"))
        if dependencies:
            lines.extend(["", f"#### {t('Dependencias')}", "", f"| {t('Tarea')} | {t('Huella')} |", "| --- | --- |"])
            for name, dependency in sorted(dependencies.items()):
                lines.append(f"| {_cell(name)} | {_digest(_mapping(dependency).get('fingerprint'))} |")
        _files(lines, "Entradas", provenance.get("inputs"), provenance.get("input_modes"), t)
        _files(lines, "Salidas", task.get("outputs"), task.get("output_modes"), t)
    return "\n".join(lines) + "\n"


def render_comparison(result: dict[str, Any], *, language: str = "es") -> str:
    """Render comparison metadata without including command or environment values."""
    t = _translator(language)
    workflow = result["workflow"]
    workflow_state = t("Sin datos suficientes" if not workflow["available"] else
                       "Modificado" if workflow["changed"] else "Sin cambios")
    lines = [f"# {t('Comparación de ejecuciones de Runledger')}", "",
             f"- {t('Anterior')}: {_cell(result['before'])}",
             f"- {t('Posterior')}: {_cell(result['after'])}",
             f"- {t('Flujo')}: {workflow_state}",
             f"- {t('Campos de ejecución modificados')}: " +
             (", ".join(_cell(field) for field in result["run_fields"]) or t("Ninguno"))]
    if result.get("task_filter"):
        lines.append(f"- {t('Tareas sin cambios ocultas')}: {_cell(result['task_filter']['omitted'])}")
    def context_cell(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, list):
            return ", ".join(_cell(item) for item in value) or "[]"
        return _cell(value)

    for field, values in sorted(result.get("context_values", {}).items()):
        if field == "workflow_file":
            lines.append(f"- {_cell(field)} · {context_cell(values.get('before'))} → {context_cell(values.get('after'))}")
        else:
            for name, change in sorted(values.items()):
                lines.append(f"- {_cell(field)} · {_cell(name)} · {context_cell(change.get('before'))} → "
                             f"{context_cell(change.get('after'))}")
    lines.extend(["", f"## {t('Tareas')}", "",
                  f"| {t('Tarea')} | {t('Cambio')} | {t('Anterior')} | {t('Posterior')} | {t('Campos modificados')} |",
                  "| --- | --- | --- | --- | --- |"])
    for task in result["tasks"]:
        fields = ", ".join(_cell(field) for field in task["fields"]) or "—"
        lines.append(f"| {_cell(task['name'])} | {_cell(task['change'])} | "
                     f"{_cell(task['before_status'])} | {_cell(task['after_status'])} | {fields} |")
    for task in result["tasks"]:
        if not task["paths"] and not task.get("provenance_unavailable") and not task.get("outcomes"):
            continue
        lines.extend(["", f"### {_cell(task['name'])}", ""])
        if "outcomes" in task:
            outcomes = task["outcomes"]
            lines.extend([f"| {t('Campos modificados')} | {t('Anterior')} | {t('Posterior')} |",
                          "| --- | --- | --- |"])
            for field in sorted(outcomes["before"].keys() | outcomes["after"].keys()):
                def describe(value: Any) -> str:
                    if field == "attempts" and isinstance(value, list):
                        return ", ".join(f"{_cell(a.get('number'))} {_cell(a.get('status'))} "
                                         f"({_cell(a.get('returncode'))})" for a in value if isinstance(a, dict)) or "—"
                    if isinstance(value, list):
                        return ", ".join(_cell(v) for v in value) or "—"
                    return _cell(value)
                lines.append(f"| {_cell(field)} | {describe(outcomes['before'].get(field))} | "
                             f"{describe(outcomes['after'].get(field))} |")
        for field, paths in sorted(task["paths"].items()):
            lines.append(f"- {_cell(field)} · " + ", ".join(_cell(path) for path in paths))
        if task.get("provenance_unavailable"):
            lines.append(f"- {t('Procedencia incompleta')}")
    timing = result.get("timing")
    comparability = result.get("timing_comparability")
    if isinstance(comparability, dict) and not comparability["comparable"]:
        lines.extend(["", f"{t('Condiciones de tiempo no comparables')} · {_cell(comparability.get('reason'))}"])
    if isinstance(timing, dict):
        lines.extend(["", f"## {t('Cambios de duración')}", ""])
        for label, key in (("Tiempo total", "wall_delta_seconds"),
                           ("Duración de tareas", "task_delta_seconds"),
                           ("Ruta crítica", "critical_path_delta_seconds")):
            lines.append(f"- {t(label)} ({t('Diferencia en segundos')}): {_duration(timing.get(key), signed=True)}")
        rows = timing.get("tasks")
        if isinstance(rows, list) and rows:
            lines.extend(["", f"| {t('Tarea')} | {t('Segundos anteriores')} | {t('Segundos posteriores')} | {t('Diferencia en segundos')} |",
                          "| --- | --- | --- | --- |"])
            for row in rows:
                if isinstance(row, dict):
                    lines.append(f"| {_cell(row.get('name'))} | {_duration(row.get('before_seconds'))} | "
                                 f"{_duration(row.get('after_seconds'))} | {_duration(row.get('delta_seconds'), signed=True)} |")
    return "\n".join(lines) + "\n"


def render_stats(result: dict[str, Any], *, language: str = "es") -> str:
    """Render grouped historical timing statistics without commands or environment values."""
    t = _translator(language)
    lines = [f"# {t('Tiempos históricos de Runledger')}", "",
             f"- {t('Ejecuciones')}: {_cell(result['examined'])}"]
    for reason, count in sorted(result["skipped"].items()):
        lines.append(f"- {t('Omitidas')}: {_cell(reason)} ({_cell(count)})")
    if not result["groups"]:
        lines.extend(["", t("Sin mediciones comparables")])
    for group in result["groups"]:
        workflow = group["workflow"]
        options = group["options"]
        boolean = lambda value: t("Sí" if value else "No")
        lines.extend(["", f"## {_cell(workflow['file'])} · {_digest(workflow.get('sha256'))}", "",
                      f"- {t('Muestras')}: {_cell(group['count'])}",
                      f"- {t('Trabajadores')}: {_cell(group['jobs'])}",
                      f"- {t('Caché')}: {boolean(options['use_cache'])}",
                      f"- {t('Restauración')}: {boolean(options['restore'])}",
                      f"- {t('Reanudación')}: {boolean(options['resume'])}",
                      f"- {t('Continuar tras fallos')}: {boolean(options['keep_going'])}",
                      *([f"- {t('Tareas forzadas')}: " + ", ".join(_cell(n) for n in options["force"])]
                        if options.get("force") else []),
                      *([f"- {t('Límite global')}: {_cell(options['run_timeout'])} s"]
                        if "run_timeout" in options else []),
                      f"- {t('Ejecuciones')}: " + ", ".join(_cell(run_id) for run_id in group["run_ids"]),
                      "", t("Duraciones en segundos"), "",
                      f"| {t('Tarea')} | {t('Estado')} | {t('Mínimo')} | {t('Mediana')} | p95 | {t('Máximo')} |",
                      "| --- | --- | --- | --- | --- | --- |"])
        rows = [(t("Tiempo total"), None, group["wall_seconds"]),
                (t("Ruta crítica"), None, group["critical_path_seconds"])]
        rows.extend((name, group["task_statuses"].get(name), values) for name, values in sorted(group["tasks"].items()))
        for name, status, values in rows:
            lines.append(f"| {_cell(name)} | {_cell(status)} | " + " | ".join(_duration(values.get(key))
                         for key in ("min", "median", "p95", "max")) + " |")
    return "\n".join(lines) + "\n"


def render_workflow_diff(result: dict[str, Any], *, language: str = "es") -> str:
    """Render definition changes without including commands or environment values."""
    t = _translator(language)
    lines = [f"# {t('Comparación de definiciones de Runledger')}", "",
             f"- {t('Anterior')} SHA-256: {_digest(result['before_sha256'])}",
             f"- {t('Posterior')} SHA-256: {_digest(result['after_sha256'])}", "",
             f"| {t('Tarea')} | {t('Cambio')} | {t('Campos modificados')} |", "| --- | --- | --- |"]
    for task in result["tasks"]:
        fields = ", ".join(_cell(field) for field in task["fields"]) or "—"
        lines.append(f"| {_cell(task['name'])} | {_cell(task['change'])} | {fields} |")
    if not result["tasks"]:
        lines.append(f"| {t('Sin cambios')} | — | — |")
    for label, key in (("Plan anterior", "plan_before"), ("Plan posterior", "plan_after"),
                       ("Afectadas antes", "affected_before"), ("Afectadas después", "affected_after")):
        if label.startswith("Plan") and not result["plan_changed"]:
            continue
        lines.extend(["", f"- {t(label)}: " + (", ".join(_cell(name) for name in result[key]) or t("Ninguno"))])
    return "\n".join(lines) + "\n"
