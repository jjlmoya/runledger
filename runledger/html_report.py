"""Render a self-contained, read-only HTML report from a saved run."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

from .events import run_journal
from .control import interruption_description
from .diagnose import diagnose_record, diagnosis_rows, suggested_checks
from .graph import RUN_STATUS_LABELS, recorded_run_graph
from .model import WorkflowError
from .report import _digest, _duration
from .storage import show_run
from .timing import analyze_timing
from .timeline import analyze_timeline

_LABELS = {
    "en": {"title": "Runledger execution report", "run": "Run", "status": "Status", "start": "Started",
           "finish": "Finished", "workers": "Workers", "workflow": "Workflow SHA-256", "tasks": "Tasks",
           "task": "Task", "seconds": "Seconds", "fingerprint": "Fingerprint", "outputs": "Outputs",
           "path": "Path", "timeline": "Task timeline", "unavailable": "Timeline unavailable", "interruption": "Interruption reason",
           "graph": "Execution graph", "graph_unavailable": "Execution graph unavailable", "critical": "Critical path",
           "diagnosis": "Failure diagnosis", "cause": "Cause", "checks": "Suggested checks"},
    "es": {"title": "Informe de ejecución de Runledger", "run": "Ejecución", "status": "Estado", "start": "Inicio",
           "finish": "Fin", "workers": "Trabajadores", "workflow": "SHA-256 del flujo", "tasks": "Tareas",
           "task": "Tarea", "seconds": "Segundos", "fingerprint": "Huella", "outputs": "Salidas",
           "path": "Ruta", "timeline": "Línea temporal", "unavailable": "Línea temporal no disponible", "interruption": "Motivo de interrupción",
           "graph": "Grafo de ejecución", "graph_unavailable": "Grafo de ejecución no disponible", "critical": "Ruta crítica",
           "diagnosis": "Diagnóstico de fallos", "cause": "Causa", "checks": "Comprobaciones sugeridas"},
}

_STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f2f5ef;color:#20352a;font:15px/1.5 system-ui,sans-serif}
main{max-width:1080px;margin:32px auto;padding:0 20px}section,header{background:white;border:1px solid #d5dfd3;border-radius:16px;padding:22px;margin:14px 0}
h1,h2,h3{line-height:1.2;margin:0 0 12px}h1{font-size:30px}h2{font-size:21px}h3{font-size:16px}
.eyebrow{color:#457154;font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase}
.meta{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:16px}
.metric{background:#edf4e9;border-radius:10px;padding:10px;overflow-wrap:anywhere}.metric small{display:block;color:#506659}
.metric.wide{grid-column:span 2}
table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:9px;border-bottom:1px solid #e1e8df;overflow-wrap:anywhere}
code{font-size:12px;overflow-wrap:anywhere}.scroll{overflow-x:auto}.status{border-radius:20px;padding:3px 9px;background:#e8eee7}
.succeeded,.cached,.restored,.resumed{background:#dcefd8}.failed,.interrupted{background:#f9ded8}
.row{display:grid;grid-template-columns:minmax(90px,180px) minmax(80px,1fr) minmax(75px,auto);align-items:center;gap:12px;margin:9px 0}
.track{width:100%;height:18px;background:#e9efe6;border-radius:5px}.bar{fill:#43835e}.muted{color:#506659;font-size:12px}
.dependency-graph{display:block}.dependency-graph .edge{fill:none;stroke:#718779;stroke-width:1.6}
.dependency-graph .node{stroke:#718779;stroke-width:1.2;fill:#e8eee7}.dependency-graph .good{fill:#dcefd8}
.dependency-graph .bad{fill:#f9ded8}.dependency-graph .active{fill:#dbeafe}
.dependency-graph .critical{stroke:#ad7100;stroke-width:2.5}.dependency-graph .edge.critical{stroke:#ad7100}
.dependency-graph text{fill:#20352a;font-family:system-ui,sans-serif;font-size:13px}
.dependency-graph .node-status{fill:#506659;font-size:11px}
@media(max-width:700px){main{margin:12px auto;padding:0 8px}section,header{padding:14px}.row{gap:5px}.meta{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""


def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True) if type(value) in (str, int, float) else "—"


def _date(value: Any) -> str | None:
    try:
        return datetime.fromisoformat(value).isoformat(sep=" ", timespec="seconds")
    except (TypeError, ValueError):
        return None


def _failure_diagnosis(record: dict[str, Any], language: str) -> str:
    if record.get("status") not in ("failed", "interrupted"):
        return ""
    try:
        diagnosis = diagnose_record(record)
        rows = diagnosis_rows(diagnosis, language=language)
        checks = suggested_checks(diagnosis, language=language)
    except (KeyError, TypeError, ValueError):
        return ""
    if not rows and not checks:
        return ""
    label = _LABELS[language]
    parts = [f'<section><h2>{label["diagnosis"]}</h2>']
    if rows:
        parts.append(f'<div class="scroll"><table><thead><tr><th>{label["task"]}</th>'
                     f'<th>{label["status"]}</th><th>{label["cause"]}</th></tr></thead><tbody>')
        for name, status, cause in rows:
            parts.append(f'<tr><td><code>{_escape(name)}</code></td><td>{_escape(status)}</td><td>{_escape(cause)}</td></tr>')
        parts.append('</tbody></table></div>')
    if checks:
        parts.append(f'<h3>{label["checks"]}</h3><ul>')
        parts.extend(f'<li>{_escape(check)}</li>' for check in checks)
        parts.append('</ul>')
    return "".join([*parts, "</section>"])


def _dependency_graph(record: dict[str, Any], language: str) -> str | None:
    """Lay out a bounded, script-free SVG using dependency depth as columns."""
    data = recorded_run_graph(record)
    if data is None:
        return None
    order, dependencies, statuses = data
    if len(order) > 200 or sum(map(len, dependencies.values())) > 1000:
        return None
    try:
        timing = analyze_timing(record)
    except (KeyError, TypeError, ValueError):
        timing = {}
    critical = timing.get("critical_path") or []
    critical_nodes = set(critical)
    critical_edges = set(zip(critical, critical[1:]))
    depth: dict[str, int] = {}
    columns: dict[int, list[str]] = {}
    for name in order:
        depth[name] = max((depth[dep] + 1 for dep in dependencies[name]), default=0)
        columns.setdefault(depth[name], []).append(name)
    width, height, gap_x, gap_y, margin = 200, 56, 68, 20, 20
    rows = max(map(len, columns.values()))
    canvas_width = 2 * margin + (max(columns) + 1) * width + max(columns) * gap_x
    canvas_height = 2 * margin + rows * height + (rows - 1) * gap_y
    positions = {}
    for column, names in columns.items():
        offset = (rows - len(names)) * (height + gap_y) / 2
        for index, name in enumerate(names):
            positions[name] = (margin + column * (width + gap_x), margin + offset + index * (height + gap_y))
    title = _LABELS[language]["graph"]
    parts = [f'<div class="scroll"><svg class="dependency-graph" role="img" aria-label="{title}" '
             f'width="{canvas_width}" height="{canvas_height}" viewBox="0 0 {canvas_width} {canvas_height}">',
             f'<title>{title}</title><defs><marker id="dependency-arrow" markerWidth="7" markerHeight="7" '
             'refX="6" refY="3.5" orient="auto"><path d="M0 0 L7 3.5 L0 7 Z" fill="#718779"/></marker>'
             '<marker id="critical-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">'
             '<path d="M0 0 L7 3.5 L0 7 Z" fill="#ad7100"/></marker></defs>']
    for name in order:
        x, y = positions[name]
        for dep in dependencies[name]:
            sx, sy = positions[dep]
            sx, sy, ey = sx + width, sy + height / 2, y + height / 2
            mid = (sx + x) / 2
            is_critical = (dep, name) in critical_edges
            edge_class = "edge critical" if is_critical else "edge"
            arrow = "critical-arrow" if is_critical else "dependency-arrow"
            parts.append(f'<path class="{edge_class}" d="M{sx:g} {sy:g} C{mid:g} {sy:g} {mid:g} {ey:g} {x:g} {ey:g}" '
                         f'marker-end="url(#{arrow})"/>')
    for name in order:
        x, y = positions[name]
        status = statuses[name]
        style = ("good" if status in ("succeeded", "cached", "restored", "resumed") else
                 "bad" if status in ("failed", "interrupted") else "active" if status == "running" else "")
        label = RUN_STATUS_LABELS[status][1 if language == "en" else 0]
        display = name if len(name) <= 24 else name[:21] + "…"
        critical_style = " critical" if name in critical_nodes else ""
        parts.append(f'<g><title>{_escape(name)} · {_escape(label)}</title>'
                     f'<rect class="node {style}{critical_style}" x="{x:g}" y="{y:g}" width="{width}" height="{height}" rx="9"/>'
                     f'<text x="{x + 12:g}" y="{y + 22:g}">{_escape(display)}</text>'
                     f'<text class="node-status" x="{x + 12:g}" y="{y + 42:g}">{_escape(label)}</text></g>')
    parts.append("</svg></div>")
    if critical:
        label = _LABELS[language]["critical"]
        duration = _duration(timing.get("critical_path_seconds"))
        parts.append(f'<p class="muted">{label} · {duration} s · ' + " → ".join(_escape(name) for name in critical) + "</p>")
    return "".join(parts)


def render_html_record(record: dict[str, Any], timeline: dict[str, Any] | None = None, *, language: str = "es") -> str:
    """Render only allowlisted metadata. All record-derived text is escaped."""
    if language not in _LABELS:
        raise ValueError("Unsupported report language")
    label = _LABELS[language]
    workflow = record.get("workflow") if isinstance(record.get("workflow"), dict) else {}
    parts = [f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
             f'<title>{label["title"]}</title><style>{_STYLE}</style></head><body><main>',
             f'<header><p class="eyebrow">Runledger</p><h1>{label["title"]}</h1><div class="meta">']
    metadata = [("run", record.get("id"))]
    if workflow.get("sha256"):
        metadata.append(("workflow", _digest(workflow["sha256"])))
    metadata.extend((("status", record.get("status")), ("start", _date(record.get("started_at"))),
                     ("finish", _date(record.get("finished_at"))), ("workers", record.get("jobs"))))
    interruption = interruption_description(record.get("interruption"), language) if record.get("status") == "interrupted" else None
    if interruption:
        metadata.append(("interruption", interruption))
    for key, value in metadata:
        css = "metric wide" if key in ("run", "workflow") else "metric"
        parts.append(f'<div class="{css}"><small>{label[key]}</small>{_escape(value)}</div>')
    parts.append('</div></header>')
    parts.append(_failure_diagnosis(record, language))
    parts.append(f'<section><h2>{label["graph"]}</h2>')
    graph = _dependency_graph(record, language)
    parts.append(graph if graph is not None else f'<p class="muted">{label["graph_unavailable"]}</p>')
    parts.append(f'</section><section><h2>{label["timeline"]}</h2>')
    if timeline and timeline.get("complete") and timeline.get("wall_seconds", 0) > 0:
        wall = timeline["wall_seconds"]
        for task in timeline["tasks"]:
            start, end = task.get("start_seconds"), task.get("end_seconds")
            if type(start) not in (int, float) or type(end) not in (int, float):
                continue
            x = max(0, min(999, start / wall * 1000))
            width = max(1, min(1000 - x, (end - start) / wall * 1000))
            parts.append(f'<div class="row"><span>{_escape(task["name"])}</span>'
                         f'<svg class="track" viewBox="0 0 1000 18" preserveAspectRatio="none" aria-hidden="true">'
                         f'<rect class="bar" x="{x:.2f}" y="1" width="{width:.2f}" height="16" rx="4"/></svg>'
                         f'<span class="muted">{start:.3f}–{end:.3f} s</span></div>')
    else:
        parts.append(f'<p class="muted">{label["unavailable"]}</p>')
    parts.append(f'</section><section><h2>{label["tasks"]}</h2><div class="scroll"><table><thead><tr>')
    for key in ("task", "status", "seconds", "fingerprint"):
        parts.append(f'<th>{label[key]}</th>')
    parts.append('</tr></thead><tbody>')
    for task in record.get("tasks", []):
        status = task.get("status")
        css = status if status in ("succeeded", "cached", "restored", "resumed", "failed", "interrupted") else ""
        parts.append(f'<tr><td>{_escape(task.get("name"))}</td><td><span class="status {css}">{_escape(status)}</span></td>'
                     f'<td>{_duration(task.get("elapsed_seconds"))}</td><td><code>{_digest(task.get("fingerprint"))}</code></td></tr>')
    parts.append('</tbody></table></div></section>')
    for task in record.get("tasks", []):
        outputs = task.get("outputs")
        if not isinstance(outputs, dict) or not outputs:
            continue
        parts.append(f'<section><h3>{label["outputs"]} · {_escape(task.get("name"))}</h3><div class="scroll"><table>'
                     f'<thead><tr><th>{label["path"]}</th><th>SHA-256</th></tr></thead><tbody>')
        for path, digest in sorted(outputs.items()):
            parts.append(f'<tr><td>{_escape(path)}</td><td><code>{_digest(digest)}</code></td></tr>')
        parts.append('</tbody></table></div></section>')
    return "".join(parts) + '</main></body></html>\n'


def render_html_report(identifier: str, root: str | Path = ".", *, language: str = "es") -> str:
    record = show_run(identifier, root)
    try:
        timeline = analyze_timeline(run_journal(record["id"], root), record)
    except (WorkflowError, OSError):
        timeline = None
    return render_html_record(record, timeline, language=language)
