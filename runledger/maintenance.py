"""Inspect and remove unreferenced objects from the local artifact store."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .events import read_journal
from .model import WorkflowError
from .pins import read_pins
from .storage import declared_outputs_match, run_lock, storage_path, valid_record

_DIGEST = re.compile(r"[0-9a-f]{64}")


def _read_record(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise WorkflowError(f"Se esperaba un archivo regular sin enlaces: {path}")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"No se puede comprobar la referencia {path}: {exc}") from exc
    if not isinstance(record, dict):
        raise WorkflowError(f"Registro no válido: {path}")
    return record


def _references(storage: Path) -> set[str]:
    if any(path.name.startswith(("prune-runs-", "prune-cache-")) for path in storage.iterdir()):
        raise WorkflowError("Hay una limpieza incompleta; revisa el directorio temporal antes de eliminar artefactos")
    referenced: set[str] = set()
    pinned = set(read_pins(storage))
    origins: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def add(outputs: Any, source: Path) -> None:
        if not isinstance(outputs, dict) or any(
            not isinstance(value, str) or not _DIGEST.fullmatch(value)
            for value in outputs.values()
        ):
            raise WorkflowError(f"Referencias de artefactos no válidas: {source}")
        referenced.update(outputs.values())

    runs = storage / "runs"
    if runs.exists():
        for directory in runs.iterdir():
            if directory.is_symlink() or not directory.is_dir():
                raise WorkflowError(f"Directorio de ejecución no válido: {directory}")
            pinned.discard(directory.name)
            path = directory / "record.json"
            record = _read_record(path)
            if (not valid_record(record, directory.name) or record["status"] == "running"
                    or (record["status"] == "succeeded" and (not record["tasks"] or any(
                        task["status"] in ("failed", "skipped", "interrupted", "running")
                        for task in record["tasks"])))):
                raise WorkflowError(f"Registro inválido o incompleto; limpieza cancelada: {path}")
            if "events_file" in record:
                try:
                    if record["events_file"] != "events.jsonl":
                        raise WorkflowError("Ruta de eventos no válida")
                    read_journal(directory / "events.jsonl", record)
                except WorkflowError as exc:
                    raise WorkflowError(f"Historial de eventos inconsistente; limpieza cancelada: {path}") from exc
            names = set()
            for task in record["tasks"]:
                if task["name"] in names or task["status"] == "running":
                    raise WorkflowError(f"Tarea duplicada o incompleta; limpieza cancelada: {path}")
                names.add(task["name"])
                outputs = task["outputs"]
                if not declared_outputs_match(task):
                    raise WorkflowError(f"Salidas inconsistentes; limpieza cancelada: {path}")
                add(outputs, path)
                fingerprint = task.get("fingerprint")
                if task["status"] == "succeeded" and isinstance(fingerprint, str) and _DIGEST.fullmatch(fingerprint):
                    origins.setdefault((directory.name, fingerprint), []).append(task)

    if pinned:
        raise WorkflowError("Faltan ejecuciones fijadas; limpieza cancelada")
    cache = storage / "cache"
    if cache.exists():
        for path in cache.iterdir():
            if path.suffix != ".json" or not _DIGEST.fullmatch(path.stem):
                raise WorkflowError(f"Entrada de caché desconocida; limpieza cancelada: {path}")
            entry = _read_record(path)
            outputs, modes, run_id = entry.get("outputs"), entry.get("modes"), entry.get("run_id")
            add(outputs, path)
            matches = ([task for task in origins.get((run_id, path.stem), []) if task["outputs"] == outputs]
                       if isinstance(run_id, str) else [])
            if (not matches
                    or (modes is not None and (
                        not isinstance(modes, dict) or set(modes) != set(outputs)
                        or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())
                        or not any(task.get("output_modes") == modes for task in matches)
                    ))):
                raise WorkflowError(f"Origen o permisos de caché inconsistentes; limpieza cancelada: {path}")
    return referenced


def prune_artifacts(root: str | Path = ".", *, apply: bool = False) -> dict[str, Any]:
    storage = storage_path(Path(root))
    result: dict[str, Any] = {"applied": apply, "files": [], "bytes": 0}
    if not storage.exists():
        return result
    with run_lock(storage):
        references = _references(storage)
        objects = storage / "objects"
        if not objects.exists():
            return result
        candidates = []
        for shard in objects.iterdir():
            if shard.is_symlink():
                raise WorkflowError(f"Enlace no permitido en el almacén: {shard}")
            if not shard.is_dir() or not re.fullmatch(r"[0-9a-f]{2}", shard.name):
                continue
            for path in shard.iterdir():
                if path.is_symlink():
                    raise WorkflowError(f"Enlace no permitido en el almacén: {path}")
                digest = shard.name + path.name
                if path.is_file() and _DIGEST.fullmatch(digest) and digest not in references:
                    candidates.append((digest, path, path.stat().st_size))
        for digest, path, size in sorted(candidates):
            if apply:
                path.unlink()
            result["files"].append(digest)
            result["bytes"] += size
    return result
