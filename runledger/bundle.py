"""Export and verify portable run evidence without extracting archives."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import math
import os
import re
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .artifacts import ArtifactStore
from .control import interruption_description
from .events import run_journal, validate_journal
from .graph import valid_recorded_graph
from .logs import task_log_paths
from .model import Workflow, WorkflowError, _windows_component_valid
from .portable_outcomes import project_outcomes, validate_outcomes, with_outcomes
from .report import render_report
from .storage import show_run, storage_path, valid_record
from .timing import _execution_conditions, _seconds, _wall_seconds, analyze_timing

_MAX_MEMBER = 16 * 1024 * 1024
_MAX_TOTAL = 64 * 1024 * 1024
_MAX_FILES = 2048
_MAX_ARCHIVE = _MAX_TOTAL + 4 * 1024 * 1024
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_LOG = re.compile(r"logs/([A-Za-z0-9][A-Za-z0-9_-]*)\.(stdout|stderr)")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_ARTIFACT = re.compile(r"artifacts/([0-9a-f]{64})")


def _json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _member_name(name: str) -> bool:
    return (name in ("manifest.json", "summary.json", "report.md", "events.jsonl")
            or bool(_LOG.fullmatch(name)) or bool(_ARTIFACT.fullmatch(name)))


def _output_path(name: str) -> bool:
    parts = name.split("/")
    return (bool(name) and "\\" not in name and "\0" not in name and not re.match(r"^[A-Za-z]:", name)
            and all(part not in ("", ".", "..") for part in parts) and parts[0].casefold() != ".runledger")


def _check_summary(summary: Any, run_id: str) -> None:
    required = {"schema_version", "id", "status", "started_at", "finished_at", "jobs", "planned_tasks", "tasks"}
    if (not isinstance(summary, dict) or type(summary.get("schema_version")) is not int
            or summary["schema_version"] not in (1, 2, 3, 4, 5, 6)
            or set(summary) != (required | ({"timing_context"} if summary["schema_version"] >= 2 else set())
                                | ({"task_outcomes"} if summary["schema_version"] == 6 else set())
                                | ({"interruption"} if summary["schema_version"] == 5 or
                                   (summary["schema_version"] == 6 and "interruption" in summary) else set()))
            or not valid_record(summary, run_id) or summary["status"] == "running"
            or type(summary["jobs"]) is not int or summary["jobs"] < 1):
        raise WorkflowError("Resumen del paquete no válido")
    if "interruption" in summary and (summary["status"] != "interrupted"
            or interruption_description(summary["interruption"], "en") is None):
        raise WorkflowError("Motivo de interrupción del paquete no válido")
    for field in ("started_at", "finished_at"):
        try:
            if datetime.fromisoformat(summary[field]).utcoffset() is None:
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as exc:
            raise WorkflowError("Fecha del paquete no válida") from exc
    planned = summary["planned_tasks"]
    if (not isinstance(planned, list) or not planned or any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in planned)
            or len(set(planned)) != len(planned)):
        raise WorkflowError("Plan del paquete no válido")
    context = summary.get("timing_context")
    if summary["schema_version"] == 4 and context is None:
        raise WorkflowError("Contexto de tiempos del paquete no válido")
    if context is not None:
        context_fields = {"workflow_file", "dependencies", "options"}
        if summary["schema_version"] >= 3:
            context_fields.add("wall_time_known")
        if (not isinstance(context, dict) or set(context) != context_fields
                or not isinstance(context["workflow_file"], str) or not context["workflow_file"]
                or any(c in context["workflow_file"] for c in "/\\\0\r\n")
                or ("wall_time_known" in context and type(context["wall_time_known"]) is not bool)
                or not valid_recorded_graph(planned, context["dependencies"])):
            raise WorkflowError("Contexto de tiempos del paquete no válido")
        options = context["options"]
        expected_options = {"use_cache", "restore", "keep_going", "resume", "force"}
        if summary["schema_version"] == 4:
            expected_options.add("run_timeout")
        if summary["schema_version"] in (5, 6) and isinstance(options, dict) and "run_timeout" in options:
            expected_options.add("run_timeout")
        if (not isinstance(options, dict) or set(options) != expected_options
                or any(type(options[k]) is not bool for k in ("use_cache", "restore", "keep_going", "resume"))
                or ("run_timeout" in options and (_seconds(options["run_timeout"]) is None or options["run_timeout"] <= 0))
                or not isinstance(options["force"], list)
                or any(not isinstance(n, str) or n not in planned for n in options["force"])
                or len(set(options["force"])) != len(options["force"])):
            raise WorkflowError("Opciones de tiempos del paquete no válidas")
    names = set()
    for task in summary["tasks"]:
        if (set(task) != {"name", "status", "fingerprint", "outputs", "output_modes", "elapsed_seconds", "returncode", "log_streams"}
                or not _NAME.fullmatch(task["name"]) or task["name"] not in planned or task["name"] in names
                or task["status"] == "running" or any(not _output_path(p) for p in task["outputs"])
                or task["log_streams"] not in ([], ["stdout", "stderr"])
                or (task["fingerprint"] is not None and (
                    not isinstance(task["fingerprint"], str) or not _DIGEST.fullmatch(task["fingerprint"])))
                or (task["returncode"] is not None and type(task["returncode"]) is not int)
                or (task["elapsed_seconds"] is not None and (
                    type(task["elapsed_seconds"]) not in (int, float)
                    or (type(task["elapsed_seconds"]) is float and not math.isfinite(task["elapsed_seconds"]))
                    or task["elapsed_seconds"] < 0))):
            raise WorkflowError("Tarea del paquete no válida")
        names.add(task["name"])
    if summary["schema_version"] == 6:
        validate_outcomes(summary["task_outcomes"], summary["tasks"], planned,
                          context["dependencies"] if context else None)
    if summary["status"] == "succeeded" and (names != set(planned) or any(
        t["status"] not in ("succeeded", "cached", "restored", "resumed") for t in summary["tasks"]
    )):
        raise WorkflowError("El estado del paquete contradice sus tareas")


def export_bundle(identifier: str, destination: str | Path, root: str | Path = ".", *,
                  include_logs: bool = False, include_artifacts: bool = False, language: str = "es") -> dict[str, Any]:
    record = show_run(identifier, root)
    if record["status"] == "running":
        raise WorkflowError("Espera a que termine la ejecución")
    conditions = _execution_conditions(record)
    workflow = record.get("workflow")
    graph = record.get("task_dependencies")
    context = None
    if (conditions is not None and isinstance(workflow, dict) and isinstance(workflow.get("file"), str)
            and valid_recorded_graph(record.get("planned_tasks"), graph)):
        context = {"workflow_file": workflow["file"], "dependencies": graph,
                   "wall_time_known": _wall_seconds(record) is not None,
                   "options": {"use_cache": conditions["use_cache"], "restore": conditions["restore"],
                               "keep_going": conditions["keep_going"], "resume": conditions["resume"],
                               "force": conditions.get("force", []),
                               **({"run_timeout": conditions["run_timeout"]} if "run_timeout" in conditions else {})}}
    interruption = record.get("interruption") if record["status"] == "interrupted" else None
    known_interruption = interruption_description(interruption, "en") is not None
    summary = {"schema_version": 6, "timing_context": context, "task_outcomes": project_outcomes(record),
               **({"interruption": interruption} if known_interruption else {}),
               **{k: record[k] for k in ("id", "status", "started_at", "finished_at")},
               "jobs": record.get("jobs", 1), "planned_tasks": record.get("planned_tasks", [t["name"] for t in record["tasks"]]),
               "tasks": [{**{k: task.get(k) for k in ("name", "status", "fingerprint", "outputs", "output_modes",
                                                      "elapsed_seconds", "returncode")},
                          "log_streams": [stream for stream in ("stdout", "stderr") if stream in task]}
                         for task in record["tasks"]]}
    _check_summary(summary, record["id"])
    members: dict[str, bytes] = {}
    total = 0

    def add(name: str, data: bytes) -> None:
        nonlocal total
        if not _member_name(name) or name in members or len(data) > _MAX_MEMBER or total + len(data) > _MAX_TOTAL:
            raise WorkflowError("El paquete supera los límites o contiene una ruta no válida")
        members[name] = data
        total += len(data)

    add("summary.json", _json(summary))
    add("report.md", render_report(record["id"], root, language=language).encode("utf-8"))
    if "events_file" in record:
        events = run_journal(record["id"], root)
        add("events.jsonl", b"".join((json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8") for e in events))
    if include_logs:
        for task in record["tasks"]:
            _, paths = task_log_paths(record["id"], task["name"], root)
            for stream, path in paths:
                with path.open("rb") as source:
                    add(f"logs/{task['name']}.{stream}", source.read(_MAX_MEMBER + 1))
    if include_artifacts:
        workspace = Workflow(Path(root).resolve(), {})
        store = ArtifactStore(storage_path(workspace.root))
        sources: dict[str, list[str]] = {}
        for task in record["tasks"]:
            for name, digest in task["outputs"].items():
                sources.setdefault(digest, []).append(name)
        for digest, paths in sorted(sources.items()):
            data = store.read_verified(digest, max_bytes=_MAX_MEMBER)
            if data is None:
                for name in paths:
                    path = workspace.path(name)
                    if path.is_file():
                        with path.open("rb") as source:
                            candidate = source.read(_MAX_MEMBER + 1)
                        if len(candidate) <= _MAX_MEMBER and _hash(candidate) == digest:
                            data = candidate
                            break
            if data is None:
                raise WorkflowError(f"Artefacto ausente, cambiado o demasiado grande: {digest}")
            add(f"artifacts/{digest}", data)
    manifest = {"schema_version": 1, "run_id": record["id"], "includes_logs": include_logs,
                "includes_events": "events.jsonl" in members,
                **({"includes_artifacts": True} if include_artifacts else {}),
                "files": {name: {"sha256": _hash(data), "size": len(data)} for name, data in members.items()}}
    add("manifest.json", _json(manifest))
    if len(members) > _MAX_FILES:
        raise WorkflowError("Demasiados archivos en el paquete")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    path = Path(destination)
    identity = None
    try:
        with path.open("xb") as output:
            identity = os.fstat(output.fileno())
            output.write(buffer.getvalue())
    except OSError:
        if identity is not None:
            try:
                if os.path.samestat(identity, path.lstat()):
                    path.unlink()
            except OSError:
                pass
        raise
    return {"status": "exported", "run_id": record["id"], "path": str(path), "files": len(members),
            "sha256": _hash(buffer.getvalue())}


def _read_verified_bundle(source: str | Path, expected_sha256: str | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, bytes]]:
    """Read and validate a single archive before exposing its metadata."""
    path = Path(source)
    try:
        if path.stat().st_size > _MAX_ARCHIVE:
            raise WorkflowError("El paquete supera el tamaño permitido")
        archive_source = path
        if expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
                raise WorkflowError("La huella SHA-256 esperada no es válida")
            with path.open("rb") as source_file:
                data = source_file.read(_MAX_ARCHIVE + 1)
            if len(data) > _MAX_ARCHIVE:
                raise WorkflowError("El paquete supera el tamaño permitido")
            if not hmac.compare_digest(_hash(data), expected_sha256.lower()):
                raise WorkflowError("La huella SHA-256 del paquete no coincide")
            archive_source = io.BytesIO(data)
        with zipfile.ZipFile(archive_source) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if (not 3 <= len(entries) <= _MAX_FILES or len(set(names)) != len(names)
                    or not {"manifest.json", "summary.json", "report.md"}.issubset(names)
                    or any(not _member_name(e.filename) or e.orig_filename != e.filename or e.is_dir()
                           or e.flag_bits & 1 or e.compress_type != zipfile.ZIP_STORED
                           or (e.external_attr >> 16) & 0o170000 not in (0, 0o100000)
                           or e.file_size > _MAX_MEMBER or e.compress_size != e.file_size for e in entries)
                    or sum(e.file_size for e in entries) > _MAX_TOTAL):
                raise WorkflowError("El paquete contiene archivos no válidos")
            contents = {entry.filename: archive.read(entry) for entry in entries}
        manifest = json.loads(contents["manifest.json"].decode("utf-8"))
        required = {"schema_version", "run_id", "includes_logs", "includes_events", "files"}
        if (not isinstance(manifest, dict) or not required <= set(manifest) or set(manifest) - required - {"includes_artifacts"}
                or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
                or not isinstance(manifest["run_id"], str) or not re.fullmatch(r"[0-9a-f]{32}", manifest["run_id"])
                or type(manifest["includes_logs"]) is not bool or type(manifest["includes_events"]) is not bool
                or type(manifest.get("includes_artifacts", False)) is not bool
                or not isinstance(manifest["files"], dict) or set(manifest["files"]) != set(contents) - {"manifest.json"}
                or manifest["includes_events"] != ("events.jsonl" in contents)
                or (not manifest["includes_logs"] and any(_LOG.fullmatch(n) for n in contents))):
            raise WorkflowError("Manifiesto del paquete no válido")
        for name, info in manifest["files"].items():
            if (not isinstance(info, dict) or type(info.get("size")) is not int
                    or info != {"sha256": _hash(contents[name]), "size": len(contents[name])}):
                raise WorkflowError("La huella de un archivo del paquete no coincide")
        summary = json.loads(contents["summary.json"].decode("utf-8"))
        _check_summary(summary, manifest["run_id"])
        expected_logs = {f"logs/{task['name']}.{stream}" for task in summary["tasks"] for stream in task["log_streams"]}
        actual_logs = {name for name in contents if _LOG.fullmatch(name)}
        if actual_logs != (expected_logs if manifest["includes_logs"] else set()):
            raise WorkflowError("Los registros de consola no coinciden con el resumen")
        expected_artifacts = {f"artifacts/{digest}" for task in summary["tasks"] for digest in task["outputs"].values()}
        actual_artifacts = {name for name in contents if _ARTIFACT.fullmatch(name)}
        if actual_artifacts != (expected_artifacts if manifest.get("includes_artifacts", False) else set()):
            raise WorkflowError("Los artefactos no coinciden con el resumen")
        if any(_hash(contents[name]) != name.split("/", 1)[1] for name in actual_artifacts):
            raise WorkflowError("La huella del artefacto no coincide")
        contents["report.md"].decode("utf-8")
        if manifest["includes_events"]:
            events = [json.loads(line) for line in contents["events.jsonl"].decode("utf-8").splitlines()]
            validate_journal(events, summary)
        return {"status": "verified", "run_id": manifest["run_id"], "files": len(contents),
                "includes_logs": manifest["includes_logs"], "includes_events": manifest["includes_events"],
                "includes_artifacts": manifest.get("includes_artifacts", False)}, summary, contents
    except WorkflowError:
        raise
    except (OSError, ValueError, TypeError, KeyError, OverflowError, UnicodeError, zipfile.BadZipFile, RuntimeError) as exc:
        raise WorkflowError("No se pudo verificar el paquete") from exc


def verify_bundle(source: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Check archive limits, member hashes and journal consistency without extraction."""
    verification, _, _ = _read_verified_bundle(source, expected_sha256)
    return verification


def inspect_bundle(source: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Return the recorded summary only after validating the archive."""
    verification, summary, _ = _read_verified_bundle(source, expected_sha256)
    return {**verification, "summary": summary}


def diagnose_bundle(source: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Diagnose verified portable evidence without opening console logs."""
    from .diagnose import diagnose_record

    _, summary, _ = _read_verified_bundle(source, expected_sha256)
    return diagnose_record(with_outcomes(summary))


def bundle_timing(source: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Return comparable timing data from a verified bundle without extracting it."""
    _, summary, _ = _read_verified_bundle(source, expected_sha256)
    result = summary_timing(summary)
    if result is None:
        raise WorkflowError("El paquete no contiene contexto suficiente para comparar tiempos")
    return result


def bundle_trace(source: str | Path, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Export a verified bundle's recorded timeline without extracting it."""
    from .timeline import analyze_timeline, timeline_trace

    _, summary, contents = _read_verified_bundle(source, expected_sha256)
    context = summary.get("timing_context")
    wall_known = (context.get("wall_time_known", summary["status"] != "interrupted")
                  if isinstance(context, dict) else summary["status"] != "interrupted")
    if "events.jsonl" not in contents or not wall_known:
        raise WorkflowError("El paquete no contiene una línea temporal fiable")
    events = [json.loads(line) for line in contents["events.jsonl"].decode("utf-8").splitlines()]
    return timeline_trace(analyze_timeline(events, summary))


def bundle_graph(source: str | Path, *, expected_sha256: str | None = None,
                 language: str = "es") -> dict[str, Any]:
    """Render recorded dependencies from a verified bundle without extracting it."""
    from .graph import render_run_mermaid

    verification, summary, _ = _read_verified_bundle(source, expected_sha256)
    context = summary.get("timing_context")
    if not isinstance(context, dict):
        raise WorkflowError("El paquete no contiene un grafo de dependencias")
    graph = render_run_mermaid({**summary, "task_dependencies": context["dependencies"]}, language=language)
    if graph is None:
        raise WorkflowError("El grafo de dependencias del paquete no está disponible")
    return {**verification, "graph": graph}


def summary_timing(summary: dict[str, Any]) -> dict[str, Any] | None:
    """Analyze an already validated bundle summary when timing context is present."""
    context = summary.get("timing_context")
    if context is None:
        return None
    options = dict(context["options"])
    options["resume"] = "recorded" if options["resume"] else None
    record = {**summary, "options": options, "task_dependencies": context["dependencies"],
              "workflow": {"file": context["workflow_file"]}}
    if not context.get("wall_time_known", summary["status"] != "interrupted"):
        record["recovery"] = {"reason": "abandoned_run"}
    return {"workflow_file": context["workflow_file"], "timing": analyze_timing(record)}


def report_bundle(source: str | Path, *, expected_sha256: str | None = None, html: bool = False,
                  language: str = "es") -> dict[str, Any]:
    """Return a recorded Markdown report or render HTML from verified metadata."""
    verification, summary, contents = _read_verified_bundle(source, expected_sha256)
    if not html:
        return {**verification, "report": contents["report.md"].decode("utf-8")}
    from .html_report import render_html_record
    from .timeline import analyze_timeline

    timeline = None
    context = summary.get("timing_context")
    if "events.jsonl" in contents and isinstance(context, dict) and context.get("wall_time_known", True):
        events = [json.loads(line) for line in contents["events.jsonl"].decode("utf-8").splitlines()]
        try:
            timeline = analyze_timeline(events, summary)
        except WorkflowError:
            pass
    record = {**summary, **({"task_dependencies": context["dependencies"]} if isinstance(context, dict) else {})}
    return {**verification, "report": render_html_record(record, timeline, language=language)}


def unpack_bundle(source: str | Path, destination: str | Path, *, expected_sha256: str | None = None,
                  preserve_modes: bool = False) -> dict[str, Any]:
    """Verify a bundle and write only its output files into a new directory."""
    verification, summary, contents = _read_verified_bundle(source, expected_sha256)
    if not verification["includes_artifacts"]:
        raise WorkflowError("El paquete no incluye artefactos")
    files = {}
    entries: dict[str, tuple[str, str]] = {}
    for task in summary["tasks"]:
        for name, digest in task["outputs"].items():
            parts = name.split("/")
            if any(not _windows_component_valid(part) or part.upper() in ("CONIN$", "CONOUT$") for part in parts):
                raise WorkflowError(f"Ruta de salida no válida para extracción: {name}")
            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                key = unicodedata.normalize("NFC", prefix).casefold()
                kind = "file" if index == len(parts) else "directory"
                if key in entries and (entries[key] != (prefix, kind) or kind == "file"):
                    raise WorkflowError(f"Rutas de salida incompatibles: {name}")
                entries[key] = (prefix, kind)
            modes = task.get("output_modes") or {}
            files[name] = (digest, modes.get(name, 0o644))

    root = Path(destination)
    root.mkdir(mode=0o700)  # Exclusive creation also rejects existing links.
    root_identity = root.lstat()
    resolved_root = root.resolve()
    created_files = []
    created_dirs = [(root, root_identity)]

    def check_root() -> None:
        current = root.lstat()
        if root.is_symlink() or not os.path.samestat(root_identity, current) or root.resolve() != resolved_root:
            raise WorkflowError("El directorio de extracción cambió")

    def check_parent(path: Path) -> None:
        check_root()
        if not path.parent.resolve().is_relative_to(resolved_root) and path != root:
            raise WorkflowError("El destino de extracción contiene un enlace")

    try:
        for name, (digest, mode) in sorted(files.items()):
            check_root()
            target = root.joinpath(*name.split("/"))
            parent = root
            for part in name.split("/")[:-1]:
                parent = parent / part
                if not parent.exists():
                    parent.mkdir(mode=0o700)
                    created_dirs.append((parent, parent.lstat()))
                if parent.is_symlink() or not parent.is_dir() or not parent.resolve().is_relative_to(resolved_root):
                    raise WorkflowError("El destino de extracción contiene un enlace")
            with target.open("xb") as output:
                created_files.append((target, os.fstat(output.fileno())))
                output.write(contents[f"artifacts/{digest}"])
            check_parent(target)
            if not os.path.samestat(created_files[-1][1], target.lstat()):
                raise WorkflowError("El archivo de extracción cambió")
            target.chmod((mode & 0o777) if preserve_modes else 0o600)
    except BaseException as exc:
        failures = []
        try:
            check_root()
        except (OSError, WorkflowError) as changed:
            raise WorkflowError(f"El destino cambió durante la extracción; revisa {root}") from changed
        for path, identity in reversed(created_files):
            try:
                check_parent(path)
                if not os.path.samestat(identity, path.lstat()):
                    raise OSError("El archivo cambió")
                path.unlink()
            except (OSError, WorkflowError):
                failures.append(str(path))
        for path, identity in reversed(created_dirs):
            try:
                check_parent(path)
                if not os.path.samestat(identity, path.lstat()):
                    raise OSError("El directorio cambió")
                path.rmdir()
            except (OSError, WorkflowError):
                failures.append(str(path))
        if failures:
            raise WorkflowError("Extracción incompleta; revisa " + ", ".join(failures)) from exc
        raise
    return {"status": "unpacked", "run_id": verification["run_id"], "destination": str(root), "files": sorted(files)}
