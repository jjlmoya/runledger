"""Persistent run records and an exclusive workspace lock."""

from __future__ import annotations

import json
import hashlib
import os
import re
import socket
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .model import WorkflowError


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def host_fingerprint() -> str:
    """Identify the host that owns a workspace lock without recording its name."""
    return hashlib.sha256(socket.gethostname().encode("utf-8")).hexdigest()


def _replace_record(source: Path, destination: Path) -> None:
    """Retry Windows sharing violations while a reader has the record open."""
    deadline = time.monotonic() + 2
    delay = 0.01
    while True:
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.2)


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _replace_record(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def storage_path(root: Path) -> Path:
    root = root.resolve()
    storage = root / ".runledger"
    if storage.is_symlink() or not storage.resolve().is_relative_to(root):
        raise WorkflowError("El directorio .runledger no puede ser un enlace externo",
                            english="The .runledger directory cannot be an external link.")
    for child in ("runs", "cache", "objects"):
        path = storage / child
        if path.is_symlink():
            raise WorkflowError(f"El directorio de estado no puede ser un enlace: {path}",
                                english=f"The state directory cannot be a link: {path}")
    return storage


@contextmanager
def run_lock(storage: Path, *, run_id: str | None = None) -> Iterator[None]:
    storage.mkdir(parents=True, exist_ok=True)
    lock = storage / "lock"
    owner = f"{os.getpid()}\n{run_id or ''}\n{uuid.uuid4().hex}\n{host_fingerprint()}\n"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise WorkflowError(
            f"Hay otra ejecución activa o un bloqueo pendiente en {lock}. "
            "Comprueba el proceso antes de retirar un bloqueo obsoleto.",
            english=f"Another run is active or a lock remains at {lock}. "
                    "Check the process before removing a stale lock."
        ) from exc
    identity = os.fstat(descriptor)
    published = False
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(owner)
        published = True
        yield
    finally:
        # A manually removed lock may have been replaced by another process.
        # Leave that process's lock in place when this context exits.
        try:
            current = lock.lstat()
        except FileNotFoundError:
            pass
        else:
            if os.path.samestat(identity, current) and lock.is_file():
                try:
                    matches = not published or lock.read_text(encoding="utf-8") == owner
                except (FileNotFoundError, UnicodeError):
                    matches = False
                if matches:
                    lock.unlink(missing_ok=True)


def valid_record(record: Any, directory: str) -> bool:
    if not isinstance(record, dict):
        return False
    if (not re.fullmatch(r"[0-9a-f]{32}", directory)
            or record.get("id") != directory
            or record.get("status") not in ("running", "succeeded", "failed", "interrupted")
            or not isinstance(record.get("started_at"), str)
            or not isinstance(record.get("tasks"), list)):
        return False
    for task in record["tasks"]:
        if (not isinstance(task, dict) or not isinstance(task.get("name"), str)
                or task.get("status") not in (
                    "running", "succeeded", "failed", "interrupted", "cached", "restored", "resumed", "skipped"
                ) or not isinstance(task.get("outputs"), dict)):
            return False
        outputs = task["outputs"]
        if any(not isinstance(name, str) or not name or "\0" in name
               or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
               for name, digest in outputs.items()):
            return False
        modes = task.get("output_modes")
        if modes is not None and (
            not isinstance(modes, dict) or set(modes) != set(outputs)
            or any(type(mode) is not int or not 0 <= mode <= 0o777 for mode in modes.values())
        ):
            return False
    return True


def declared_outputs_match(task: dict[str, Any]) -> bool:
    """Check declared outputs when a completed task has provenance."""
    provenance = task.get("provenance")
    if task["status"] not in ("succeeded", "cached", "restored", "resumed") or provenance is None:
        return True
    if not isinstance(provenance, dict) or "outputs" not in provenance:
        return False
    declared = provenance["outputs"]
    return (isinstance(declared, list) and all(isinstance(name, str) for name in declared)
            and len(declared) == len(set(declared)) and set(declared) == set(task["outputs"]))


def history(root: str | Path = ".") -> list[dict[str, Any]]:
    storage = storage_path(Path(root))
    runs = storage / "runs"
    if not runs.exists():
        return []
    records = []
    for path in runs.glob("*/record.json"):
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if valid_record(record, path.parent.name):
                records.append(record)
        except (OSError, ValueError):
            continue
    def started_key(record: dict[str, Any]) -> tuple[bool, datetime, str]:
        try:
            started = datetime.fromisoformat(record["started_at"])
            # Older records may contain a date or a timestamp without a zone.
            if started.utcoffset() is None:
                started = started.replace(tzinfo=timezone.utc)
            return True, started, record["id"]
        except (ValueError, OverflowError):
            return False, datetime.min.replace(tzinfo=timezone.utc), record["id"]

    return sorted(records, key=started_key, reverse=True)


def query_history(root: str | Path = ".", *, statuses: list[str] | None = None,
                  tasks: list[str] | None = None, limit: int | None = None,
                  offset: int = 0) -> list[dict[str, Any]]:
    """Filter recorded runs before slicing the newest-first results."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise WorkflowError("limit debe ser un entero positivo")
    if type(offset) is not int or offset < 0:
        raise WorkflowError("offset debe ser un entero no negativo")
    if statuses and any(status not in ("running", "succeeded", "failed", "interrupted") for status in statuses):
        raise WorkflowError("Estado de ejecución no válido")
    if tasks and any(not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", task) for task in tasks):
        raise WorkflowError("Nombre de tarea no válido")
    records = [record for record in history(root)
               if (not statuses or record["status"] in statuses)
               and (not tasks or any(task["name"] in tasks for task in record["tasks"]))]
    return records[offset:None if limit is None else offset + limit]


def show_run(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{4,32}", identifier):
        raise WorkflowError("El identificador debe contener entre 4 y 32 caracteres hexadecimales",
                            english="The run ID must contain 4 to 32 hexadecimal characters.")
    if len(identifier) == 32:
        directory = storage_path(Path(root)) / "runs" / identifier
        path = directory / "record.json"
        if not directory.is_symlink() and not path.is_symlink() and path.is_file():
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if valid_record(record, identifier):
                    return record
            except (OSError, ValueError):
                pass
        raise WorkflowError(f"Ejecución desconocida: {identifier}", code="unknown_run",
                            english=f"Unknown run: {identifier}")
    matches = [record for record in history(root) if record["id"].startswith(identifier)]
    if not matches:
        raise WorkflowError(f"Ejecución desconocida: {identifier}", code="unknown_run",
                            english=f"Unknown run: {identifier}")
    if len(matches) > 1:
        raise WorkflowError(f"Identificador ambiguo: {identifier}", code="ambiguous_run",
                            english=f"Ambiguous run ID: {identifier}")
    return matches[0]
