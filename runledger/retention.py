"""Prune old run directories while preserving ledger references."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .audit import _audit
from .model import WorkflowError
from .pins import read_pins
from .storage import run_lock, storage_path


def prune_runs(root: str | Path = ".", *, keep: int, apply: bool = False,
               older_than_days: int | None = None) -> dict[str, Any]:
    """Keep the newest runs and every run referenced by cache or retained runs."""
    if type(keep) is not int or keep < 1:
        raise WorkflowError("keep debe ser un entero positivo")
    cutoff = None
    if older_than_days is not None:
        if type(older_than_days) is not int or older_than_days < 1:
            raise WorkflowError("older_than_days debe ser un entero positivo")
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
        except OverflowError as exc:
            raise WorkflowError("El límite de antigüedad está fuera de rango") from exc
    storage = storage_path(Path(root))
    result: dict[str, Any] = {"applied": apply, "keep": keep, "removed": [], "retained": []}
    if cutoff is not None:
        result.update(older_than_days=older_than_days, cutoff=cutoff.isoformat())
    if not storage.exists():
        return result
    with run_lock(storage):
        audit = _audit(storage)
        if audit["status"] != "ok":
            raise WorkflowError("El historial no supera audit; limpieza cancelada")
        runs = storage / "runs"
        if not runs.exists():
            return result
        records = {}
        dates = {}
        for directory in runs.iterdir():
            record = json.loads((directory / "record.json").read_text(encoding="utf-8"))
            try:
                date = datetime.fromisoformat(record["started_at"])
                if date.utcoffset() is None:
                    raise ValueError("zona horaria ausente")
            except ValueError as exc:
                raise WorkflowError(f"Fecha de ejecución no válida: {directory.name}") from exc
            records[directory.name] = record
            dates[directory.name] = date

        references: dict[str, set[str]] = {identifier: set() for identifier in records}
        successful = ("succeeded", "cached", "restored", "resumed")
        for identifier, record in records.items():
            for task in record["tasks"]:
                field = "cached_from" if task["status"] in ("cached", "restored") else (
                    "resumed_from" if task["status"] == "resumed" else None)
                if field is None:
                    continue
                source = task.get(field)
                if not isinstance(source, str) or source not in records or source == identifier:
                    raise WorkflowError(f"Referencia de ejecución no válida: {identifier}")
                matches = [other for other in records[source]["tasks"] if other["name"] == task["name"]
                           and other["status"] in successful and other.get("fingerprint") == task.get("fingerprint")
                           and other["outputs"] == task["outputs"]
                           and other.get("output_modes") == task.get("output_modes")]
                if len(matches) != 1:
                    raise WorkflowError(f"Origen de tarea inconsistente: {identifier}")
                references[identifier].add(source)

        newest = sorted(records, key=lambda identifier: (dates[identifier], identifier), reverse=True)
        retained = set(newest[:keep])
        if cutoff is not None:
            retained.update(identifier for identifier in newest if dates[identifier] >= cutoff)
        retained.update(read_pins(storage))
        cache = storage / "cache"
        if cache.exists():
            for path in cache.iterdir():
                retained.add(json.loads(path.read_text(encoding="utf-8"))["run_id"])
        pending = list(retained)
        while pending:
            identifier = pending.pop()
            for source in references[identifier] - retained:
                retained.add(source)
                pending.append(source)
        candidates = [identifier for identifier in newest if identifier not in retained]
        result.update(removed=candidates, retained=[identifier for identifier in newest if identifier in retained])

        # Refuse to remove files that Runledger does not recognize.
        for identifier in candidates:
            directory = runs / identifier
            allowed = {"record.json"}
            if records[identifier].get("events_file") == "events.jsonl":
                allowed.add("events.jsonl")
            if "recovery_original_journal_sha256" in records[identifier]:
                allowed.add("events.pre-recovery.jsonl")
            request = directory / "cancel.request"
            if request.is_file() and not request.is_symlink() and request.stat().st_size == 0:
                allowed.add("cancel.request")
            for task in records[identifier]["tasks"]:
                allowed.update(task[stream] for stream in ("stdout", "stderr") if stream in task)
            if any(path.is_symlink() or not path.is_file() or path.name not in allowed for path in directory.iterdir()):
                raise WorkflowError(f"Archivos desconocidos en {identifier}; limpieza cancelada")
        if not apply or not candidates:
            return result

        staging = Path(tempfile.mkdtemp(prefix="prune-runs-", dir=storage))
        moved = []
        try:
            for identifier in candidates:
                os.replace(runs / identifier, staging / identifier)
                moved.append(identifier)
        except BaseException as exc:
            try:
                for identifier in reversed(moved):
                    os.replace(staging / identifier, runs / identifier)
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
