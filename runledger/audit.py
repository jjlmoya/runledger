"""Verify the integrity of the local ledger without changing its contents."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .events import read_journal
from .graph import valid_recorded_graph
from .fingerprint import digest_file
from .logs import validate_attempt_ranges
from .model import WorkflowError
from .pins import read_pins
from .storage import declared_outputs_match, run_lock, storage_path, valid_record

_DIGEST = re.compile(r"[0-9a-f]{64}")
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_TASK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def _outputs_valid(outputs: Any) -> bool:
    return isinstance(outputs, dict) and all(
        isinstance(name, str) and name and "\0" not in name and "\\" not in name
        and not name.startswith("/") and name.split("/")[0].casefold() != ".runledger"
        and all(part not in (".", "..") for part in name.split("/"))
        and isinstance(digest, str) and _DIGEST.fullmatch(digest)
        for name, digest in outputs.items()
    )


def _audit(storage: Path) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    counts = {"runs": 0, "cache_entries": 0, "objects": 0}
    origins: dict[tuple[str, str], list[dict[str, Any]]] = {}
    records: dict[str, dict[str, Any]] = {}
    objects: set[str] = set()
    required: set[str] = set()

    def issue(code: str, path: Path, message: str) -> None:
        issues.append({"code": code, "path": path.relative_to(storage).as_posix(), "message": message})

    def read(path: Path) -> dict[str, Any] | None:
        if path.is_symlink() or not path.is_file():
            issue("invalid_file", path, "El archivo falta o no es un archivo regular sin enlaces.")
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            issue("unreadable_json", path, "No se pudo leer el documento JSON.")
            return None
        if not isinstance(value, dict):
            issue("invalid_json", path, "Se esperaba un objeto JSON.")
            return None
        return value

    def directory(name: str) -> Path | None:
        path = storage / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            issue("invalid_directory", path, "Se esperaba un directorio sin enlaces.")
            return None
        return path if path.exists() else None

    # A crash during staged deletion can leave references outside the normal
    # ledger directories. Block further pruning until they have been reviewed.
    for path in storage.iterdir():
        if path.name.startswith(("prune-runs-", "prune-cache-")):
            issue("unfinished_prune", path, "Hay una limpieza incompleta; revisa el directorio temporal.")

    runs = directory("runs")
    if runs:
        for path in sorted(runs.iterdir()):
            if path.is_symlink() or not path.is_dir() or not _RUN_ID.fullmatch(path.name):
                issue("invalid_run_directory", path, "Directorio de ejecución no válido.")
                continue
            counts["runs"] += 1
            record = read(path / "record.json")
            if record is None:
                continue
            if not valid_record(record, path.name):
                issue("invalid_run", path / "record.json", "La estructura del registro no es válida.")
                continue
            records[path.name] = record
            if "recovery_original_journal_sha256" in record:
                digest = record["recovery_original_journal_sha256"]
                backup = path / "events.pre-recovery.jsonl"
                if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                    issue("invalid_recovery_backup", path / "record.json",
                          "La huella del historial original no es válida.")
                elif backup.is_symlink() or not backup.is_file():
                    issue("missing_recovery_backup", backup, "Falta la copia regular del historial original.")
                else:
                    try:
                        matches = digest_file(backup) == digest
                    except OSError:
                        matches = False
                    if not matches:
                        issue("corrupt_recovery_backup", backup, "La copia del historial original no coincide con su huella.")
            if record["status"] == "running":
                issue("unfinished_run", path / "record.json", "La ejecución quedó abierta sin un proceso activo.")
            if "events_file" in record and record["status"] != "running":
                try:
                    if record["events_file"] != "events.jsonl":
                        raise WorkflowError("La ruta del historial de eventos no es válida")
                    read_journal(path / "events.jsonl", record)
                except WorkflowError as exc:
                    issue("invalid_event_log", path / "events.jsonl", str(exc))
            if record["status"] == "succeeded" and (not record["tasks"] or any(
                task["status"] in ("failed", "skipped", "interrupted", "running") for task in record["tasks"]
            )):
                issue("inconsistent_run", path / "record.json", "El estado de la ejecución contradice sus tareas.")
            graph = record.get("task_dependencies")
            graph_valid = valid_recorded_graph(record.get("planned_tasks"), graph)
            if "task_dependencies" in record and not graph_valid:
                issue("invalid_task_graph", path / "record.json", "El grafo de tareas registrado no es válido.")
            names = set()
            for task in record["tasks"]:
                name = task["name"]
                if task["status"] == "running":
                    issue("unfinished_task", path / "record.json", "Una tarea quedó abierta sin un proceso activo.")
                if not _TASK_NAME.fullmatch(name) or name in names:
                    issue("invalid_task", path / "record.json", "Nombre de tarea no válido o duplicado.")
                    continue
                names.add(name)
                provenance = task.get("provenance")
                dependencies = provenance.get("dependencies") if isinstance(provenance, dict) else None
                if graph_valid and (name not in graph or isinstance(dependencies, dict)
                                    and set(dependencies) != set(graph[name])):
                    issue("inconsistent_task_graph", path / "record.json",
                          "Las dependencias no coinciden con la procedencia de la tarea.")
                if not _outputs_valid(task["outputs"]):
                    issue("invalid_outputs", path / "record.json", "Las rutas de salida no son válidas.")
                if not declared_outputs_match(task):
                    issue("inconsistent_outputs", path / "record.json", "Las salidas no coinciden con la procedencia.")
                fingerprint = task.get("fingerprint")
                if ((fingerprint is not None and (
                        not isinstance(fingerprint, str) or not _DIGEST.fullmatch(fingerprint)))
                        or (fingerprint is None and task["status"] in (
                            "succeeded", "cached", "restored", "resumed"))):
                    issue("invalid_fingerprint", path / "record.json", "La huella de la tarea no es válida.")
                if task["status"] == "succeeded" and isinstance(fingerprint, str) and _DIGEST.fullmatch(fingerprint):
                    origins.setdefault((path.name, fingerprint), []).append(task)
                log_sizes = {}
                for stream in ("stdout", "stderr"):
                    if stream not in task:
                        continue
                    expected = f"{name}.{stream}"
                    if task[stream] != expected:
                        issue("invalid_log", path / "record.json", "La ruta del registro de salida no es válida.")
                        continue
                    log = path / expected
                    if log.is_symlink() or not log.is_file():
                        issue("missing_log", log, "Falta el archivo de salida de la tarea.")
                    else:
                        try:
                            log_sizes[stream] = log.stat().st_size
                        except OSError:
                            issue("unreadable_log", log, "No se pudo consultar el tamaño del registro.")
                try:
                    validate_attempt_ranges(task, log_sizes)
                except WorkflowError as exc:
                    issue("invalid_attempt_ranges", path / "record.json", f"{name}: {exc}")

            if "planned_tasks" in record:
                planned = record["planned_tasks"]
                if (not isinstance(planned, list) or not planned or any(
                        not isinstance(name, str) or not _TASK_NAME.fullmatch(name) for name in planned)
                        or len(set(planned)) != len(planned) or not names <= set(planned)
                        or (record["status"] == "succeeded" and names != set(planned))):
                    issue("inconsistent_plan", path / "record.json", "Las tareas no coinciden con el plan registrado.")

    try:
        pins = read_pins(storage)
    except WorkflowError as exc:
        issue("invalid_pins", storage / "pins.json", str(exc))
    else:
        for identifier in pins:
            if identifier not in records:
                issue("missing_pinned_run", storage / "pins.json", f"No existe la ejecución fijada {identifier}.")

    # Validate task-level reuse references independently of cache entries. A
    # resumed run can refer to an earlier run even when no cache entry exists.
    tasks_by_run = {identifier: {task["name"]: task for task in record["tasks"]}
                    for identifier, record in records.items()}
    edges = {}
    for identifier, tasks in tasks_by_run.items():
        path = storage / "runs" / identifier / "record.json"
        for name, task in tasks.items():
            if not _TASK_NAME.fullmatch(name):
                continue
            field = ("cached_from" if task["status"] in ("cached", "restored") else
                     "resumed_from" if task["status"] == "resumed" else None)
            if field is None:
                continue
            source = task.get(field)
            origin = tasks_by_run.get(source, {}).get(name) if isinstance(source, str) else None
            if (source == identifier or origin is None or origin["status"] not in ("succeeded", "cached", "restored", "resumed")
                    or not task.get("fingerprint") or origin.get("fingerprint") != task.get("fingerprint")
                    or origin["outputs"] != task["outputs"] or origin.get("output_modes") != task.get("output_modes")):
                issue("invalid_task_reference", path, f"La referencia de la tarea {name} no coincide con su origen.")
            else:
                edges[(identifier, name)] = (source, name)

    visited = set()
    for node in edges:
        chain = []
        positions = {}
        current = node
        while current in edges and current not in visited and current not in positions:
            positions[current] = len(chain)
            chain.append(current)
            current = edges[current]
        if current in positions:
            for identifier, name in chain[positions[current]:]:
                issue("cyclic_task_reference", storage / "runs" / identifier / "record.json",
                      f"La referencia de la tarea {name} forma un ciclo.")
        visited.update(chain)

    cache = directory("cache")
    if cache:
        for path in sorted(cache.iterdir()):
            if path.suffix != ".json" or not _DIGEST.fullmatch(path.stem):
                issue("invalid_cache_path", path, "Nombre de entrada de caché no válido.")
                continue
            counts["cache_entries"] += 1
            entry = read(path)
            if entry is None:
                continue
            outputs, modes, run_id = entry.get("outputs"), entry.get("modes"), entry.get("run_id")
            if (not _outputs_valid(outputs) or not isinstance(run_id, str)
                    or not _RUN_ID.fullmatch(run_id)
                    or (modes is not None and (
                        not isinstance(modes, dict) or set(modes) != set(outputs)
                        or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())
                    ))):
                issue("invalid_cache", path, "La estructura de la entrada de caché no es válida.")
                continue
            matches = [task for task in origins.get((run_id, path.stem), []) if task["outputs"] == outputs]
            if not matches:
                issue("orphan_cache", path, "La entrada no coincide con su ejecución de origen.")
            elif modes is not None and not any(task.get("output_modes") == modes for task in matches):
                issue("inconsistent_cache_modes", path, "Los permisos no coinciden con la ejecución de origen.")
            # Older cache entries have no modes and may predate the object store.
            if modes is not None:
                required.update(outputs.values())

    store = directory("objects")
    if store:
        for shard in sorted(store.iterdir()):
            if shard.is_symlink() or not shard.is_dir() or not re.fullmatch(r"[0-9a-f]{2}", shard.name):
                issue("invalid_object_path", shard, "Directorio de artefactos no válido.")
                continue
            for path in sorted(shard.iterdir()):
                digest = shard.name + path.name
                if path.is_symlink() or not path.is_file() or not _DIGEST.fullmatch(digest):
                    issue("invalid_object_path", path, "Ruta de artefacto no válida.")
                    continue
                counts["objects"] += 1
                objects.add(digest)
                try:
                    if digest_file(path) != digest:
                        issue("corrupt_object", path, "El contenido no coincide con su huella.")
                except OSError:
                    issue("unreadable_object", path, "No se pudo leer el artefacto.")
    for digest in sorted(required - objects):
        issue("missing_object", storage / "objects" / digest[:2] / digest[2:],
              "Una entrada de caché referencia un artefacto ausente.")
    issues.sort(key=lambda item: (item["path"], item["code"]))
    return {"status": "issues" if issues else "ok", "counts": counts, "issues": issues}


def audit_state(root: str | Path = ".") -> dict[str, Any]:
    """Audit a stable ledger snapshot, leaving an absent ledger absent."""
    storage = storage_path(Path(root))
    if not storage.exists():
        return {"status": "ok", "counts": {"runs": 0, "cache_entries": 0, "objects": 0}, "issues": []}
    if not storage.is_dir():
        raise WorkflowError("El estado de Runledger debe ser un directorio")
    with run_lock(storage):
        return _audit(storage)
