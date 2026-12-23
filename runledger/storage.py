"""Persistent run records and an exclusive workspace lock."""

from __future__ import annotations

import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .model import WorkflowError


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def storage_path(root: Path) -> Path:
    root = root.resolve()
    storage = root / ".runledger"
    if storage.is_symlink() or not storage.resolve().is_relative_to(root):
        raise WorkflowError("El directorio .runledger no puede ser un enlace externo")
    for child in ("runs", "cache", "objects"):
        path = storage / child
        if path.is_symlink():
            raise WorkflowError(f"El directorio de estado no puede ser un enlace: {path}")
    return storage


@contextmanager
def run_lock(storage: Path) -> Iterator[None]:
    storage.mkdir(parents=True, exist_ok=True)
    lock = storage / "lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise WorkflowError(
            f"Hay otra ejecución activa o un bloqueo pendiente en {lock}. "
            "Comprueba el proceso antes de retirar un bloqueo obsoleto."
        ) from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(str(os.getpid()) + "\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def history(root: str | Path = ".") -> list[dict[str, Any]]:
    storage = storage_path(Path(root))
    runs = storage / "runs"
    if not runs.exists():
        return []
    records = []
    for path in runs.glob("*/record.json"):
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(records, key=lambda item: item["started_at"], reverse=True)


def show_run(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{4,32}", identifier):
        raise WorkflowError("El identificador debe contener entre 4 y 32 caracteres hexadecimales")
    matches = [record for record in history(root) if record["id"].startswith(identifier)]
    if not matches:
        raise WorkflowError(f"Ejecución desconocida: {identifier}")
    if len(matches) > 1:
        raise WorkflowError(f"Identificador ambiguo: {identifier}")
    return matches[0]
