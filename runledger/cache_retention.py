"""Limit cache entries without changing recorded runs or project outputs."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .audit import _audit
from .model import WorkflowError
from .storage import run_lock, storage_path


def prune_cache(root: str | Path = ".", *, keep: int, apply: bool = False) -> dict[str, Any]:
    """Keep the newest cache entries by their source run's start time."""
    if type(keep) is not int or keep < 0:
        raise WorkflowError("keep debe ser un entero no negativo")
    storage = storage_path(Path(root))
    result: dict[str, Any] = {"applied": apply, "keep": keep, "removed": [], "retained": [], "bytes": 0}
    if not storage.exists():
        return result
    with run_lock(storage):
        if _audit(storage)["status"] != "ok":
            raise WorkflowError("El historial no supera audit; limpieza de caché cancelada")
        cache = storage / "cache"
        if not cache.exists():
            return result
        entries = []
        for path in cache.iterdir():
            # The audit above validates entry names, files and origin references.
            entry = json.loads(path.read_text(encoding="utf-8"))
            record = json.loads((storage / "runs" / entry["run_id"] / "record.json").read_text(encoding="utf-8"))
            try:
                started = datetime.fromisoformat(record["started_at"])
                if started.utcoffset() is None:
                    raise ValueError("zona horaria ausente")
            except (KeyError, TypeError, ValueError) as exc:
                raise WorkflowError("Fecha de origen de caché no válida; limpieza cancelada") from exc
            entries.append((started, path.name, path, path.stat().st_size))
        entries.sort(reverse=True)
        selected = entries[keep:]
        result.update(retained=[item[2].stem for item in entries[:keep]],
                      removed=[item[2].stem for item in selected], bytes=sum(item[3] for item in selected))
        if not apply or not selected:
            return result
        staging = Path(tempfile.mkdtemp(prefix="prune-cache-", dir=storage))
        moved = []
        try:
            for _, _, path, _ in selected:
                os.replace(path, staging / path.name)
                moved.append(path)
        except BaseException as exc:
            try:
                for path in reversed(moved):
                    os.replace(staging / path.name, path)
                staging.rmdir()
            except OSError as recovery:
                raise WorkflowError(f"No se pudo revertir la limpieza; revisa {staging}") from recovery
            if not isinstance(exc, OSError):
                raise
            raise WorkflowError("No se pudo preparar la limpieza; se revirtieron los cambios") from exc
        try:
            shutil.rmtree(staging)
        except OSError as exc:
            raise WorkflowError(f"No se pudo eliminar el directorio temporal {staging}") from exc
    return result
