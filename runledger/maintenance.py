"""Inspect and remove unreferenced objects from the local artifact store."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .model import WorkflowError
from .storage import run_lock, storage_path

_DIGEST = re.compile(r"[0-9a-f]{64}")


def _read_record(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise WorkflowError(f"No se siguen enlaces en el estado: {path}")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"No se puede comprobar la referencia {path}: {exc}") from exc
    if not isinstance(record, dict):
        raise WorkflowError(f"Registro no válido: {path}")
    return record


def _references(storage: Path) -> set[str]:
    referenced: set[str] = set()

    def add(outputs: Any, source: Path) -> None:
        if not isinstance(outputs, dict) or any(
            not isinstance(value, str) or not _DIGEST.fullmatch(value)
            for value in outputs.values()
        ):
            raise WorkflowError(f"Referencias de artefactos no válidas: {source}")
        referenced.update(outputs.values())

    cache = storage / "cache"
    if cache.exists():
        for path in cache.iterdir():
            if path.suffix == ".json":
                add(_read_record(path).get("outputs"), path)

    runs = storage / "runs"
    if runs.exists():
        for directory in runs.iterdir():
            if directory.is_symlink() or not directory.is_dir():
                raise WorkflowError(f"Directorio de ejecución no válido: {directory}")
            path = directory / "record.json"
            record = _read_record(path)
            tasks = record.get("tasks")
            if not isinstance(tasks, list) or any(not isinstance(task, dict) for task in tasks):
                raise WorkflowError(f"Lista de tareas no válida: {path}")
            for task in tasks:
                add(task.get("outputs"), path)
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
