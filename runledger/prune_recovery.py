"""Restore files left in staging directories by an interrupted prune."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .audit import _audit, _outputs_valid
from .events import read_journal
from .fingerprint import digest_file
from .model import WorkflowError
from .storage import declared_outputs_match, run_lock, storage_path, valid_record

_RUN = re.compile(r"[0-9a-f]{32}")
_STAGE = re.compile(r"prune-(runs|cache)-[a-z0-9_]{8}")
_TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def _json_file(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise WorkflowError(f"Archivo temporal no válido: {path.name}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise WorkflowError(f"Registro temporal no válido: {path.name}") from exc
    if not isinstance(value, dict):
        raise WorkflowError(f"Registro temporal no válido: {path.name}")
    return value


def _run_record(directory: Path) -> dict[str, Any]:
    if directory.is_symlink() or not directory.is_dir() or not _RUN.fullmatch(directory.name):
        raise WorkflowError("Directorio temporal de ejecución no válido")
    record = _json_file(directory / "record.json")
    if not valid_record(record, directory.name) or record["status"] == "running":
        raise WorkflowError(f"Ejecución temporal no válida: {directory.name}")
    allowed = {"record.json"}
    if "events_file" in record:
        if record["events_file"] != "events.jsonl":
            raise WorkflowError("Ruta de eventos no válida")
        allowed.add("events.jsonl")
        read_journal(directory / "events.jsonl", record)
    if "recovery_original_journal_sha256" in record:
        backup = directory / "events.pre-recovery.jsonl"
        if (backup.is_symlink() or not backup.is_file()
                or digest_file(backup) != record["recovery_original_journal_sha256"]):
            raise WorkflowError("Copia del historial original no válida")
        allowed.add(backup.name)
    request = directory / "cancel.request"
    if request.is_file() and not request.is_symlink() and request.stat().st_size == 0:
        allowed.add(request.name)
    names = set()
    for task in record["tasks"]:
        name = task["name"]
        if (not _TASK.fullmatch(name) or name in names or task["status"] == "running"
                or not _outputs_valid(task["outputs"]) or not declared_outputs_match(task)
                or (record["status"] == "succeeded" and task["status"] in ("failed", "skipped", "interrupted"))):
            raise WorkflowError("Tarea temporal no válida")
        names.add(name)
        for stream in ("stdout", "stderr"):
            if stream in task:
                if task[stream] != f"{name}.{stream}":
                    raise WorkflowError("Ruta de registro no válida")
                allowed.add(task[stream])
                log = directory / task[stream]
                if log.is_symlink() or not log.is_file():
                    raise WorkflowError("Registro de tarea temporal ausente")
    if any(p.is_symlink() or not p.is_file() or p.name not in allowed for p in directory.iterdir()):
        raise WorkflowError(f"Archivos desconocidos en {directory.name}")
    return record


def recover_prune(root: str | Path = ".", *, apply: bool = False) -> dict[str, Any]:
    """Preview or restore staged entries without overwriting existing ledger entries."""
    storage = storage_path(Path(root))
    result: dict[str, Any] = {"applied": apply, "moves": []}
    if not storage.exists():
        return result
    with run_lock(storage):
        stages = sorted(p for p in storage.iterdir() if p.name.startswith(("prune-runs-", "prune-cache-")))
        moves: list[tuple[Path, Path]] = []
        staged_runs: dict[str, dict[str, Any]] = {}
        cache_entries: list[Path] = []
        destinations: set[Path] = set()
        for stage in stages:
            match = _STAGE.fullmatch(stage.name)
            if not match or stage.is_symlink() or not stage.is_dir():
                raise WorkflowError(f"Directorio temporal no válido: {stage.name}")
            kind = match[1]
            parent = storage / kind
            if parent.exists() and not parent.is_dir():
                raise WorkflowError(f"Directorio de destino no válido: {kind}")
            for entry in sorted(stage.iterdir()):
                dest = parent / entry.name
                if dest.exists() or dest.is_symlink() or dest in destinations:
                    raise WorkflowError(f"El destino ya existe: {kind}/{entry.name}")
                destinations.add(dest)
                if kind == "runs":
                    staged_runs[entry.name] = _run_record(entry)
                else:
                    if entry.is_symlink() or not entry.is_file() or not re.fullmatch(r"[0-9a-f]{64}\.json", entry.name):
                        raise WorkflowError("Entrada temporal de caché no válida")
                    cache_entries.append(entry)
                moves.append((entry, dest))

        for entry in cache_entries:
            value = _json_file(entry)
            run_id, outputs, modes = value.get("run_id"), value.get("outputs"), value.get("modes")
            if not isinstance(run_id, str) or not _RUN.fullmatch(run_id) or not _outputs_valid(outputs):
                raise WorkflowError("Referencia temporal de caché no válida")
            if modes is not None and (not isinstance(modes, dict) or set(modes) != set(outputs)
                                      or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())):
                raise WorkflowError("Permisos temporales de caché no válidos")
            record = staged_runs.get(run_id)
            if record is None:
                directory = storage / "runs" / run_id
                if directory.is_symlink() or not directory.is_dir():
                    raise WorkflowError("Origen de caché temporal ausente")
                record = _json_file(directory / "record.json")
                if not valid_record(record, run_id) or record["status"] == "running":
                    raise WorkflowError("Origen de caché temporal no válido")
            matches = [task for task in record["tasks"] if task["status"] == "succeeded"
                       and task.get("fingerprint") == entry.stem and task["outputs"] == outputs
                       and (modes is None or task.get("output_modes") == modes)]
            if len(matches) != 1:
                raise WorkflowError("El origen de la caché temporal no coincide")

        # Restore runs before cache entries, so cache references never point at
        # a run that is still staged during a partial recovery.
        moves.sort(key=lambda pair: (pair[1].parent.name != "runs", str(pair[1])))
        result["moves"] = [{"from": f"{src.parent.name}/{src.name}",
                            "to": f"{dst.parent.name}/{dst.name}"} for src, dst in moves]
        if not apply:
            return result
        moved = []
        try:
            for src, dst in moves:
                dst.parent.mkdir(exist_ok=True)
                if dst.exists() or dst.is_symlink():
                    raise WorkflowError(f"El destino ya existe: {dst.name}")
                os.rename(src, dst)
                moved.append((src, dst))
        except (OSError, WorkflowError) as exc:
            try:
                for src, dst in reversed(moved):
                    os.rename(dst, src)
            except OSError as rollback:
                raise WorkflowError("No se pudo revertir la recuperación; revisa .runledger") from rollback
            raise WorkflowError("No se pudo recuperar la limpieza; se revirtieron los movimientos") from exc
        for stage in stages:
            stage.rmdir()
        result["audit"] = _audit(storage)["status"]
    return result
