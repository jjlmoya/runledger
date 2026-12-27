"""Keep selected runs and their dependencies through history pruning."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .model import WorkflowError
from .storage import now, run_lock, show_run, storage_path, write_json

_RUN_ID = re.compile(r"[0-9a-f]{32}")


def read_pins(storage: Path) -> dict[str, dict[str, str]]:
    """Read the pin index without following links or creating state."""
    path = storage / "pins.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise WorkflowError("El índice de ejecuciones fijadas debe ser un archivo regular sin enlaces")
    if not path.exists():
        return {}
    try:
        pins = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(pins, dict):
            raise ValueError("se esperaba un objeto")
        for identifier, entry in pins.items():
            if (not _RUN_ID.fullmatch(identifier) or not isinstance(entry, dict)
                    or set(entry) != {"pinned_at", "note"}
                    or not isinstance(entry["note"], str) or len(entry["note"]) > 500
                    or not isinstance(entry["pinned_at"], str)
                    or datetime.fromisoformat(entry["pinned_at"]).utcoffset() is None):
                raise ValueError("entrada no válida")
    except (OSError, ValueError, UnicodeError) as exc:
        raise WorkflowError("El índice de ejecuciones fijadas no es válido") from exc
    return pins


def list_pins(root: str | Path = ".") -> dict[str, dict[str, str]]:
    storage = storage_path(Path(root))
    return read_pins(storage)


def set_pin(identifier: str, root: str | Path = ".", *, note: str = "", remove: bool = False) -> dict[str, Any]:
    """Pin or unpin a recorded run using its full ID or a unique prefix."""
    if not isinstance(note, str) or len(note) > 500:
        raise WorkflowError("La nota debe contener como máximo 500 caracteres")
    record = show_run(identifier, root)
    storage = storage_path(Path(root))
    with run_lock(storage):
        # Resolve again under the lock in case pruning ran after the first lookup.
        record = show_run(record["id"], root)
        if record["status"] == "running":
            raise WorkflowError("No se puede fijar una ejecución activa")
        pins = read_pins(storage)
        identifier = record["id"]
        if remove:
            changed = pins.pop(identifier, None) is not None
        else:
            changed = identifier not in pins
            if changed:
                pins[identifier] = {"pinned_at": now(), "note": note}
        if changed:
            write_json(storage / "pins.json", pins)
        return {"id": identifier, "pinned": not remove, "changed": changed, "entry": pins.get(identifier)}
