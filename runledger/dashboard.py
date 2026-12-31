"""Local dashboard and isolated demonstration workflow."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
from pathlib import Path
import re
import secrets
from socketserver import TCPServer
import sys
import tempfile
from threading import Event, Lock, Timer
from typing import Any, Iterator
from urllib.parse import parse_qs, urlsplit
import webbrowser

from .compare import compare_runs
from .diagnose import diagnose_run
from .doctor import readiness_summary
from .engine import run_workflow
from .explain import explain_workflow
from .fingerprint import digest_json
from .impact import analyze_impact, git_changed_paths, select_affected
from .html_report import render_html_report
from .logs import attempt_log_ranges, task_log_paths
from .attempts import display_attempts
from .model import Workflow, WorkflowError, is_local_path, load_workflow
from .patterns import valid_pattern
from .preview import preview_workflow
from .report import render_comparison
from .resume import resume_targets
from .storage import query_history, show_run, storage_path
from .pins import list_pins
from .schedule import estimate_scaling, estimate_schedule, plan_schedule
from .stats import run_stats
from .timing import analyze_timing, task_time_budget
from .timeline import run_timeline
from .verify import verify_run

_MAX_DASHBOARD_LOG_BYTES = 64 * 1024


def dashboard_origin(value: str) -> str:
    """Accept a single explicit HTTPS origin for a trusted forwarding proxy."""
    match = re.fullmatch(r"https://([a-z0-9.-]+)(?::([0-9]{1,5}))?", value)
    if not match:
        raise WorkflowError("El origen permitido debe ser una dirección HTTPS sin ruta")
    labels = match[1].split(".")
    if (len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                               for label in labels)
            or (match[2] is not None and not 1 <= int(match[2]) <= 65535)):
        raise WorkflowError("El origen permitido debe tener un dominio HTTPS válido")
    return value


@contextmanager
def demo_workflow() -> Iterator[Workflow]:
    """Build a disposable project with a real, reproducible task graph."""
    with tempfile.TemporaryDirectory(prefix="runledger-demo-") as directory:
        root = Path(directory).resolve()
        (root / "demo_tasks.py").write_bytes(files("runledger").joinpath("demo_tasks.py").read_bytes())
        (root / "measurements.csv").write_text(
            "service,latency_ms\nAPI,38\nAPI,44\nAPI,41\nWorker,72\nWorker,67\n"
            "Worker,75\nStorage,21\nStorage,24\nStorage,19\n", encoding="utf-8",
        )
        def task(name: str, inputs: list[str], output: str, dependencies: list[str]) -> dict[str, Any]:
            return {"argv": [sys.executable, "demo_tasks.py", name], "inputs": ["demo_tasks.py", *inputs],
                    "outputs": [output], "depends_on": dependencies, "cache": True}

        manifest = {"tasks": {
            "read_data": task("read_data", ["measurements.csv"], "build/data.json", []),
            "aggregate": task("aggregate", ["build/data.json"], "build/summary.json", ["read_data"]),
            "check_quality": task("check_quality", ["build/data.json"], "build/quality.json", ["read_data"]),
            "publish_report": task("publish_report", ["build/summary.json", "build/quality.json"],
                                   "build/report.md", ["aggregate", "check_quality"]),
        }}
        path = root / "workflow.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        workflow = load_workflow(path)
        for fresh in (True, False, True):
            result = run_workflow(workflow, jobs=2, use_cache=not fresh)
            if result["status"] != "succeeded":
                raise RuntimeError("No se pudo preparar el flujo de demostración")
        yield workflow


def _names(value: Any) -> list[str]:
    return [name for name in value if isinstance(name, str)] if isinstance(value, list) else []


def impact_digest(workflow: Workflow, selection: dict[str, Any]) -> str:
    return digest_json({"workflow": workflow.source_sha256, "selection": selection})


def impact_spec(query: dict[str, list[str]]) -> dict[str, Any]:
    keys = set(query) & {"path", "git", "base"}
    if keys == {"path"} and 1 <= len(query["path"]) <= 100 and all(0 < len(path) <= 4096 for path in query["path"]):
        return {"paths": query["path"]}
    if keys == {"git"} and query["git"] == ["1"]:
        return {"git": True}
    if keys == {"base"} and len(query["base"]) == 1 and 0 < len(query["base"][0]) <= 1024:
        return {"base": query["base"][0]}
    raise ValueError("Solicitud inválida")


def public_run(record: dict[str, Any]) -> dict[str, Any]:
    """Expose only display fields to the browser."""
    tasks = []
    for task in record["tasks"]:
        provenance = task.get("provenance")
        dependencies = provenance.get("dependencies") if isinstance(provenance, dict) else None
        if task["status"] == "skipped":
            dependencies = dict.fromkeys(_names(task.get("depends_on")))
        cache = task.get("cache")
        tasks.append({
            "name": task["name"], "status": task["status"],
            "elapsed_seconds": task.get("elapsed_seconds"),
            "dependencies": list(dependencies) if isinstance(dependencies, dict) else None,
            "outputs": list(task.get("outputs") or {}),
            "cache_reason": cache.get("reason") if isinstance(cache, dict) else None,
            "blocked_by": _names(task.get("blocked_by")),
            "attempts": display_attempts(task.get("attempts")),
        })
    critical = None
    if record.get("status") == "succeeded":
        try:
            timing = analyze_timing(record)
            if timing["complete"]:
                critical = {"tasks": timing["critical_path"], "seconds": timing["critical_path_seconds"]}
        except WorkflowError:
            pass
    interruption = record.get("interruption")
    changed_outputs = {}
    if interruption == "outputs_changed" and isinstance(record.get("changed_outputs"), dict):
        for name, paths in record["changed_outputs"].items():
            if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) and isinstance(paths, list):
                changed_outputs[name] = [path for path in paths if is_local_path(path)]
    fingerprint_checks = []
    if interruption == "fingerprint_unverified" and isinstance(record.get("fingerprint_checks"), list):
        for check in record["fingerprint_checks"]:
            if (isinstance(check, dict) and isinstance(check.get("name"), str)
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", check["name"])
                    and check.get("status") in ("changed", "unverifiable")):
                paths = check.get("paths") if isinstance(check.get("paths"), list) else []
                fingerprint_checks.append({"name": check["name"], "status": check["status"],
                                           "paths": [path for path in paths if is_local_path(path)],
                                           **({"patterns": [p for p in check["patterns"] if is_local_path(p) and valid_pattern(p)]}
                                              if check.get("reason") == "required_input_globs_missing"
                                              and isinstance(check.get("patterns"), list) else {})})
    selection = record.get("selection")
    impact = selection.get("impact") if isinstance(selection, dict) else None
    selection_summary = None
    if isinstance(impact, dict):
        affected = impact.get("tasks") if isinstance(impact.get("tasks"), list) else []
        selection_summary = {"paths": _names(impact.get("paths")), "git": selection.get("git") is True,
                             "base": selection.get("base") if isinstance(selection.get("base"), str) else None,
                             "tasks": [item["name"] for item in affected if isinstance(item, dict) and isinstance(item.get("name"), str)]}
    return {key: record.get(key) for key in ("id", "status", "started_at", "finished_at", "jobs")} | {
        "interruption": interruption if record.get("status") == "interrupted" and isinstance(interruption, str)
        and interruption in ("run_timeout", "cancel_requested", "abandoned_run", "workflow_changed", "outputs_changed", "fingerprint_unverified") else None,
        "tasks": tasks, "critical_path": critical, "selection": selection_summary,
        **({"changed_outputs": changed_outputs} if interruption == "outputs_changed" else {}),
        **({"fingerprint_checks": fingerprint_checks} if interruption == "fingerprint_unverified" else {}),
    }


def public_task_logs(
    identifier: str,
    task_name: str,
    root: str | Path,
    stream: str = "both",
    attempt: int | None = None,
) -> dict[str, Any]:
    """Return bounded text streams without exposing their local paths."""
    task, paths = task_log_paths(identifier, task_name, root, stream)
    ranges = attempt_log_ranges(task, attempt) if attempt is not None else None
    streams = []
    for name, path in paths:
        size = path.stat().st_size
        start, end = ranges[name] if ranges is not None else (0, size)
        if end > size:
            raise WorkflowError("El registro del intento está incompleto")
        offset = max(start, end - _MAX_DASHBOARD_LOG_BYTES)
        with path.open("rb") as source:
            source.seek(offset)
            content = source.read(end - offset)
        truncated = offset > start
        streams.append({
            "name": name,
            "text": content.decode("utf-8", errors="replace"),
            "truncated": truncated,
        })
    return {"task": task_name, "status": task["status"], "streams": streams}


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = False

    def server_bind(self) -> None:
        # HTTPServer normally resolves the address with getfqdn, which can
        # block on DNS even for the local dashboard.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def __init__(self, address: tuple[str, int], workflow: Workflow | None = None, *, root: Path | None = None,
                 workflow_path: Path | None = None, allow_run: bool = False, allowed_origin: str | None = None):
        self.forwarded_origin = dashboard_origin(allowed_origin) if allowed_origin is not None else None
        if workflow is not None and root is not None:
            raise WorkflowError("Indica un flujo de demostración o un proyecto")
        if workflow is None and (root is None or not root.is_dir()):
            raise WorkflowError("El directorio del proyecto no existe")
        if allow_run and workflow is None and workflow_path is None:
            raise WorkflowError("Para ejecutar desde el panel, indica --workflow")
        self.workflow = workflow
        self.root = workflow.root if workflow is not None else root.resolve()
        self.workflow_path = (self.root / workflow.source_name if workflow is not None and workflow.source_name
                              else workflow_path.resolve() if workflow_path is not None else None)
        if self.workflow_path is not None and load_workflow(self.workflow_path).root != self.root:
            raise WorkflowError("El flujo debe estar en el directorio del proyecto")
        storage_path(self.root)
        self.is_demo = workflow is not None
        self.can_run = self.is_demo or allow_run
        self.default_jobs = 2 if self.is_demo else 1
        self.token = secrets.token_urlsafe(32) if self.can_run else None
        self.run_lock = Lock()
        self.control_lock = Lock()
        self.cancel_event: Event | None = None
        self.cancel_key: str | None = None
        super().__init__(address, DashboardHandler)

    def request_cancel(self, key: str | None = None, *, shutdown: bool = False) -> bool:
        with self.control_lock:
            if self.cancel_event is None or (not shutdown and (
                self.cancel_key is None or key is None or not re.fullmatch(r"[0-9a-f]{32}", key)
                or not secrets.compare_digest(key, self.cancel_key)
            )):
                return False
            self.cancel_event.set()
            return True

    def configured_workflow(self) -> Workflow:
        if self.is_demo:
            return self.workflow
        if self.workflow_path is None:
            raise WorkflowError("Configura un flujo para ejecutarlo")
        workflow = load_workflow(self.workflow_path)
        if workflow.root != self.root:
            raise WorkflowError("El flujo debe estar en el directorio del proyecto")
        return workflow

    def resume_targets(self, identifier: str, workflow: Workflow) -> list[str]:
        return resume_targets(identifier, workflow)

    @property
    def allowed_origins(self) -> set[str]:
        port = self.server_address[1]
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if self.forwarded_origin is not None:
            origins.add(self.forwarded_origin)
        return origins


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardServer

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def send_body(self, status: HTTPStatus, body: bytes, content_type: str, *, policy: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", policy or "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: HTTPStatus, value: Any) -> None:
        self.send_body(status, json.dumps(value).encode("utf-8"), "application/json; charset=utf-8")

    def allowed(self) -> bool:
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        allowed_hosts = {urlsplit(value).netloc for value in self.server.allowed_origins}
        if len(self.headers.get_all("Host", [])) != 1 or len(self.headers.get_all("Origin", [])) > 1 or host not in allowed_hosts or (
            origin is not None and origin not in self.server.allowed_origins
        ):
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "Origen no permitido"})
            return False
        return True

    def do_GET(self) -> None:
        if not self.allowed():
            return
        route = urlsplit(self.path)
        if route.path == "/api/targets":
            if self.server.workflow_path is None:
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "Configura un flujo para consultar tareas"})
                return
            try:
                if route.query:
                    raise ValueError
                workflow = self.server.configured_workflow()
            except (OSError, ValueError) as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc) or "Solicitud inválida"})
                return
            self.send_json(HTTPStatus.OK, {"targets": list(workflow.tasks)})
            return
        if route.path == "/api/plan":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=105)
                impact_fields = {"path", "git", "base", "impact_sha256"}
                has_impact = bool(set(query) & impact_fields)
                if (set(query) - ({"target", "fresh", "resume", "jobs", "against"} | impact_fields) or query.get("fresh", ["0"]) not in (["0"], ["1"])
                        or ("against" in query and (len(query["against"]) != 1 or not re.fullmatch(r"[0-9a-f]{32}", query["against"][0])))
                        or ("jobs" in query and (len(query["jobs"]) != 1 or not re.fullmatch(r"(?:[1-9]|1[0-6])", query["jobs"][0])))
                        or (has_impact and ("target" in query or "resume" in query or len(query.get("impact_sha256", [])) != 1
                            or not re.fullmatch(r"[0-9a-f]{64}", query["impact_sha256"][0])))
                        or ("target" in query and (len(query["target"]) != 1 or
                            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", query["target"][0])))
                        or ("resume" in query and ("target" in query or query.get("fresh", ["0"]) != ["0"]
                            or len(query["resume"]) != 1 or not re.fullmatch(r"[0-9a-f]{32}", query["resume"][0])))):
                    raise ValueError("Solicitud inválida")
                workflow = self.server.configured_workflow()
                against = query.get("against", [None])[0]
                if against:
                    baseline = show_run(against, self.server.root)
                    if baseline["status"] == "running":
                        raise WorkflowError("Espera a que termine la ejecución de referencia")
                resume = query.get("resume", [None])[0]
                targets = self.server.resume_targets(resume, workflow) if resume else query.get("target")
                jobs = int(query.get("jobs", [str(self.server.default_jobs)])[0])
                if has_impact:
                    spec = impact_spec(query)
                    selection = select_affected(workflow, None, spec.get("paths"), git=spec.get("git", False), base=spec.get("base"))
                    if selection is None or impact_digest(workflow, selection) != query["impact_sha256"][0]:
                        raise WorkflowError("El impacto cambió. Consulta de nuevo antes de previsualizar")
                    targets = [task["name"] for task in selection["impact"]["tasks"]]
                if has_impact and not targets:
                    tasks, schedule = [], {"jobs": jobs, "task_count": 0, "waves": []}
                    explanation = {"baseline": against, "tasks": []} if against else None
                else:
                    use_cache = query.get("fresh", ["0"]) != ["1"]
                    explanation = explain_workflow(workflow, against, targets, resume=resume, use_cache=use_cache) if against else None
                    decisions = (explanation["tasks"] if explanation else
                                 preview_workflow(workflow, targets, resume=resume, use_cache=use_cache))
                    if explanation:
                        decisions = [{"name": item["name"], "status": item["preview"], "reason": item["reason"],
                                      **({"patterns": item["patterns"]} if item.get("patterns") else {})} for item in decisions]
                    tasks = [{"name": item["name"], "status": item["status"], "reason": item.get("reason"),
                              "dependencies": list(workflow.tasks[item["name"]].depends_on),
                              **({"patterns": item["patterns"]} if item.get("patterns") else {})} for item in decisions]
                    schedule = plan_schedule(workflow, targets, jobs=jobs)
            except (OSError, ValueError) as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc) or "Solicitud inválida"})
                return
            self.send_json(HTTPStatus.OK, {"tasks": tasks, "schedule": schedule,
                                         **({"explanation": explanation} if explanation else {})})
            return
        if route.path == "/api/state":
            try:
                query = (parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
                         if route.query else {})
                if (set(query) - {"status", "offset", "pinned"} or any(len(values) != 1 for values in query.values())
                        or ("status" in query and query["status"][0] not in ("running", "succeeded", "failed", "interrupted"))
                        or ("offset" in query and not re.fullmatch(r"[0-9]{1,9}", query["offset"][0]))
                        or ("pinned" in query and query["pinned"][0] != "1")):
                    raise ValueError
                status = query.get("status", [None])[0]
                offset = int(query.get("offset", ["0"])[0])
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            try:
                pins = list_pins(self.server.root)
            except (OSError, WorkflowError):
                pins, pin_error = {}, True
            else:
                pin_error = False
            try:
                if "pinned" in query:
                    records = [record for record in query_history(self.server.root, statuses=[status] if status else None)
                               if record["id"] in pins][offset:offset + 31]
                else:
                    records = query_history(self.server.root, statuses=[status] if status else None, limit=31, offset=offset)
            except (OSError, WorkflowError) as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self.send_json(HTTPStatus.OK, {"runs": [dict(public_run(record), **({"pin": pins[record["id"]]} if record["id"] in pins else {})) for record in records[:30]],
                                         "pin_error": pin_error,
                                         "history_page": {"offset": offset, "size": 30, "has_more": len(records) > 30},
                                         "token": self.server.token, "can_run": self.server.can_run,
                                         "is_demo": self.server.is_demo,
                                         "default_jobs": self.server.default_jobs,
                                         "can_analyze": self.server.workflow_path is not None,
                                         "project": self.server.root.name or "Proyecto"})
            return
        if route.path == "/api/stats":
            if route.query:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            try:
                result = run_stats(self.server.root)
            except (OSError, WorkflowError) as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/impact":
            if self.server.workflow_path is None:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Configura un flujo para consultar el impacto"})
                return
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=101)
                if (set(query) - {"path", "git", "base"} or not query
                        or ("git" in query and query["git"] != ["1"])
                        or ("base" in query and ("git" in query or len(query["base"]) != 1
                                                or not query["base"][0] or len(query["base"][0]) > 1024))
                        or any(not path or len(path) > 4096 for path in query.get("path", []))):
                    raise ValueError
                workflow = load_workflow(self.server.workflow_path)
                if workflow.root != self.server.root:
                    raise WorkflowError("El flujo debe estar en el directorio del proyecto")
                base = query.get("base", [None])[0]
                from_git = "git" in query or "base" in query
                changed = git_changed_paths(self.server.root, base) if from_git else []
                result = analyze_impact(workflow, query.get("path", []), git_paths=changed)
                selection = {"impact": result, "scope": [], "git": from_git, "base": base}
            except ValueError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc) if isinstance(exc, WorkflowError) else "Solicitud inválida"})
                return
            except OSError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo consultar el flujo"})
                return
            self.send_json(HTTPStatus.OK, {**result, "selection_sha256": impact_digest(workflow, selection)})
            return
        if route.path == "/api/logs":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=4)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            if (set(query) - {"run", "task", "stream", "attempt"} or not {"run", "task"} <= set(query)
                    or any(len(values) != 1 for values in query.values())
                    or ("attempt" in query and not re.fullmatch(r"(?:[1-9]|10|11)", query["attempt"][0]))):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            try:
                result = public_task_logs(
                    query["run"][0], query["task"][0], self.server.root,
                    query.get("stream", ["both"])[0], int(query["attempt"][0]) if "attempt" in query else None,
                )
            except WorkflowError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            except OSError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudieron leer los registros"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/doctor":
            try:
                if route.query or self.server.workflow_path is None:
                    raise ValueError
                workflow = load_workflow(self.server.workflow_path)
                if workflow.root != self.server.root:
                    raise ValueError
                result = readiness_summary(workflow)
            except (ValueError, WorkflowError, OSError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo comprobar el flujo"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/diagnose":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
                if set(query) != {"run"} or len(query["run"]) != 1 or not re.fullmatch(r"[0-9a-f]{32}", query["run"][0]):
                    raise ValueError
                result = diagnose_run(query["run"][0], self.server.root)
            except (ValueError, WorkflowError, OSError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo consultar el diagnóstico"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/timeline":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
                if set(query) != {"run"} or len(query["run"]) != 1 or not re.fullmatch(r"[0-9a-f]{32}", query["run"][0]):
                    raise ValueError
                result = run_timeline(query["run"][0], self.server.root)
            except (ValueError, WorkflowError, OSError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo consultar la línea temporal"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/estimate":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
                if (set(query) not in ({"run", "jobs"}, {"run", "scale_to"}) or any(len(values) != 1 for values in query.values())
                        or not re.fullmatch(r"[0-9a-f]{32}", query["run"][0])
                        or self.server.workflow_path is None):
                    raise ValueError
                mode = "jobs" if "jobs" in query else "scale_to"
                if not re.fullmatch(r"[0-9]{1,2}", query[mode][0]) or not 1 <= int(query[mode][0]) <= 32:
                    raise ValueError
                workflow = load_workflow(self.server.workflow_path)
                if workflow.root != self.server.root:
                    raise ValueError
                record = show_run(query["run"][0], self.server.root)
                targets = record.get("planned_tasks") if record.get("workflow", {}).get("sha256") == workflow.source_sha256 else None
                count = int(query[mode][0])
                result = (estimate_schedule(workflow, record, targets, jobs=count) if mode == "jobs"
                          else estimate_scaling(workflow, record, targets, max_jobs=count))
            except (ValueError, WorkflowError, OSError, AttributeError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo calcular la estimación"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/report.html":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
                if (set(query) != {"run", "language"} or any(len(values) != 1 for values in query.values())
                        or not re.fullmatch(r"[0-9a-f]{32}", query["run"][0]) or query["language"][0] not in ("en", "es")):
                    raise ValueError
                report = render_html_report(query["run"][0], self.server.root, language=query["language"][0])
            except (ValueError, WorkflowError, OSError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo exportar el informe"})
                return
            self.send_body(HTTPStatus.OK, report.encode("utf-8"), "text/html; charset=utf-8",
                           policy="default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            return
        if route.path == "/api/verify":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
                if ("run" not in query or set(query) - {"run", "workflow"}
                        or any(len(values) != 1 for values in query.values())
                        or not re.fullmatch(r"[0-9a-f]{32}", query["run"][0])
                        or ("workflow" in query and (query["workflow"] != ["1"] or self.server.workflow_path is None))):
                    raise ValueError
                result = verify_run(query["run"][0], self.server.root, inputs=True,
                                    workflow_file=self.server.workflow_path if "workflow" in query else None)
            except (ValueError, WorkflowError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Ejecución o solicitud no válida"})
                return
            except OSError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudieron comprobar los archivos"})
                return
            fields = ("task", "path", "status", "expected", "actual", "expected_mode", "actual_mode")
            for group in ("files", "inputs"):
                result[group] = [{key: item[key] for key in fields if key in item} for item in result[group]]
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path == "/api/task-budget":
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
                if (set(query) != {"before", "after", "limit"} or any(len(v) != 1 for v in query.values())
                        or any(not re.fullmatch(r"[0-9a-f]{32}", query[key][0]) for key in ("before", "after"))
                        or query["before"] == query["after"]
                        or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6})?", query["limit"][0])):
                    raise ValueError()
                before, after = (analyze_timing(show_run(query[key][0], self.server.root)) for key in ("before", "after"))
                result = task_time_budget(before, after, float(query["limit"][0]))
            except (ValueError, OSError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudo comparar el presupuesto"})
                return
            self.send_json(HTTPStatus.OK, result)
            return
        if route.path in ("/api/diff", "/api/diff.md"):
            try:
                query = parse_qs(route.query, keep_blank_values=True, strict_parsing=True)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            allowed = {"before", "after", "language"} if route.path == "/api/diff.md" else {"before", "after"}
            if (not {"before", "after"}.issubset(query) or not set(query).issubset(allowed)
                    or any(len(values) != 1 for values in query.values())
                    or query.get("language", ["es"])[0] not in ("es", "en")):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
                return
            try:
                result = compare_runs(query["before"][0], query["after"][0], self.server.root)
            except WorkflowError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            except OSError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "No se pudieron comparar las ejecuciones"})
                return
            if route.path == "/api/diff.md":
                markdown = render_comparison(result, language=query.get("language", ["es"])[0])
                self.send_body(HTTPStatus.OK, markdown.encode("utf-8"), "text/markdown; charset=utf-8")
            else:
                self.send_json(HTTPStatus.OK, result)
            return
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
                  "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8")}
        if route.path not in assets:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Recurso desconocido"})
            return
        name, content_type = assets[route.path]
        body = files("runledger").joinpath("dashboard_assets", name).read_bytes()
        self.send_body(HTTPStatus.OK, body, content_type)

    def do_POST(self) -> None:
        # Consume small request bodies before an early rejection. Closing a
        # socket with unread data can reset the connection on Windows and hide
        # the HTTP response from the client.
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        try:
            self.connection.settimeout(5)
            payload = self.rfile.read(length) if 0 < length <= 16384 else b""
        except OSError:
            return
        if not self.allowed():
            return
        if self.path not in ("/api/run", "/api/cancel-run"):
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "Recurso desconocido"})
            return
        if not self.server.can_run:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "El proyecto es de solo lectura"})
            return
        token = self.headers.get("X-Runledger-Token", "")
        if not token.isascii() or not secrets.compare_digest(token, self.server.token):
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "Token inválido"})
            return
        try:
            if not 0 < length <= 16384 or len(payload) != length or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(payload)
            if not isinstance(body, dict):
                raise ValueError
            if self.path == "/api/run":
                if (set(body) - {"fresh", "targets", "resume", "jobs", "impact", "impact_sha256"} or "fresh" not in body
                        or type(body["fresh"]) is not bool or sum(key in body for key in ("targets", "resume", "impact")) > 1
                        or ("jobs" in body and (type(body["jobs"]) is not int or not 1 <= body["jobs"] <= 16))):
                    raise ValueError
                if ("impact" in body) != ("impact_sha256" in body):
                    raise ValueError
                if "impact" in body:
                    impact = body["impact"]
                    if (not isinstance(body["impact_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", body["impact_sha256"])
                            or not isinstance(impact, dict) or set(impact) not in ({"paths"}, {"git"}, {"base"})):
                        raise ValueError
                    if "paths" in impact and (not isinstance(impact["paths"], list) or not 1 <= len(impact["paths"]) <= 100
                        or any(not isinstance(path, str) or not 1 <= len(path) <= 4096 for path in impact["paths"])):
                        raise ValueError
                    if "git" in impact and impact["git"] is not True:
                        raise ValueError
                    if "base" in impact and (not isinstance(impact["base"], str) or not 1 <= len(impact["base"]) <= 1024):
                        raise ValueError
                if "resume" in body and (body["fresh"] or not isinstance(body["resume"], str)
                                         or not re.fullmatch(r"[0-9a-f]{32}", body["resume"])):
                    raise ValueError
                if "targets" in body and (not isinstance(body["targets"], list) or not body["targets"]
                    or len(body["targets"]) > 100 or any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name)
                                                        for name in body["targets"])
                    or len(set(body["targets"])) != len(body["targets"])):
                    raise ValueError
            if self.path == "/api/cancel-run" and body:
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
            return
        if self.path == "/api/cancel-run":
            if not self.server.request_cancel(self.headers.get("X-Runledger-Run-Key")):
                self.send_json(HTTPStatus.CONFLICT, {"error": "No hay una ejecución activa para esta solicitud"})
            else:
                self.send_json(HTTPStatus.OK, {"status": "cancellation_requested"})
            return
        run_key = self.headers.get("X-Runledger-Run-Key")
        if run_key is not None and not re.fullmatch(r"[0-9a-f]{32}", run_key):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Solicitud inválida"})
            return
        cancel_event = Event()
        with self.server.control_lock:
            if not self.server.run_lock.acquire(blocking=False):
                self.send_json(HTTPStatus.CONFLICT, {"error": "Ya hay una ejecución activa"})
                return
            self.server.cancel_event = cancel_event
            self.server.cancel_key = run_key
        try:
            try:
                workflow = self.server.configured_workflow()
                targets = body.get("targets")
                selection = None
                if "resume" in body:
                    targets = self.server.resume_targets(body["resume"], workflow)
                if "impact" in body:
                    impact = body["impact"]
                    selection = select_affected(workflow, None, impact.get("paths"), git=impact.get("git", False), base=impact.get("base"))
                    if selection is None or impact_digest(workflow, selection) != body["impact_sha256"]:
                        raise WorkflowError("El impacto cambió. Consulta de nuevo antes de ejecutar")
                    targets = [task["name"] for task in selection["impact"]["tasks"]]
                    if not targets:
                        self.send_json(HTTPStatus.OK, {"id": None, "status": "no_tasks", "tasks": []})
                        return
                result = run_workflow(workflow, targets=targets, jobs=body.get("jobs", self.server.default_jobs),
                                      use_cache=not body["fresh"], resume=body.get("resume"), selection=selection, cancel_event=cancel_event)
            except (OSError, WorkflowError) as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self.send_json(HTTPStatus.OK, public_run(result))
        finally:
            with self.server.control_lock:
                self.server.cancel_event = None
                self.server.cancel_key = None
            self.server.run_lock.release()


def serve_dashboard(port: int = 0, *, browser: bool = True, root: Path | None = None,
                    workflow_path: Path | None = None, allow_run: bool = False,
                    allowed_origin: str | None = None) -> None:
    if not 0 <= port <= 65535:
        raise ValueError("El puerto debe estar entre 0 y 65535")
    if allow_run and workflow_path is None:
        raise WorkflowError("Para ejecutar desde el panel, indica --workflow")
    if workflow_path is not None and root is None:
        root = workflow_path.resolve().parent
    with (demo_workflow() if root is None else nullcontext(None)) as workflow:
        with DashboardServer(("127.0.0.1", port), workflow, root=root, workflow_path=workflow_path,
                             allow_run=allow_run, allowed_origin=allowed_origin) as server:
            url = f"http://127.0.0.1:{server.server_address[1]}"
            print(f"Panel local: {url}", flush=True)
            print("Pulsa Ctrl+C para cerrar.", flush=True)
            if browser:
                timer = Timer(0.2, webbrowser.open, args=(url,))
                timer.daemon = True
                timer.start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.request_cancel(shutdown=True)
