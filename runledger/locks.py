"""Inspect and recover abandoned workspace locks on the same host."""

from __future__ import annotations

import os
import re
import stat
import uuid
from pathlib import Path
from typing import Any

from .control import process_state
from .model import WorkflowError
from .storage import host_fingerprint, storage_path


def _inspect(path: Path) -> tuple[dict[str, Any], os.stat_result | None, bytes | None]:
    unknown = {"status": "unknown", "reason": "invalid_lock"}
    try:
        identity = path.lstat()
    except FileNotFoundError:
        return {"status": "absent"}, None, None
    if not stat.S_ISREG(identity.st_mode):
        return unknown, None, None
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not os.path.samestat(identity, os.fstat(stream.fileno())):
                return {"status": "unknown", "reason": "lock_changed"}, None, None
            data = stream.read(513)
        if not os.path.samestat(identity, path.lstat()):
            return {"status": "unknown", "reason": "lock_changed"}, None, None
        fields = data.decode("ascii").splitlines()
    except (OSError, UnicodeError):
        return unknown, None, None
    if len(data) > 512 or len(fields) not in (2, 3, 4):
        return unknown, None, None
    if len(fields) < 4:
        return {"status": "unknown", "reason": "legacy_lock"}, None, None
    pid, run_id, token, host = fields
    if (not re.fullmatch(r"[1-9][0-9]{0,9}", pid) or int(pid) >= 2 ** 32
            or (run_id and not re.fullmatch(r"[0-9a-f]{32}", run_id))
            or not re.fullmatch(r"[0-9a-f]{32}", token) or not re.fullmatch(r"[0-9a-f]{64}", host)):
        return unknown, None, None
    details = {"pid": int(pid), "run_id": run_id or None}
    if host != host_fingerprint():
        return {"status": "unknown", "reason": "different_host", **details}, None, None
    state = process_state(int(pid))
    if state == "unknown":
        return {"status": "unknown", "reason": "process_unknown", **details}, None, None
    return {"status": "active" if state == "alive" else "stale", **details}, identity, data


def inspect_lock(root: str | Path = ".", *, apply: bool = False) -> dict[str, Any]:
    """Remove only a confirmed dead local owner's lock, when explicitly requested."""
    storage = storage_path(Path(root))
    lock = storage / "lock"
    guard = storage / "unlock.lock"
    if not apply or not storage.exists():
        result = _inspect(lock)[0]
        guard_status = _inspect(guard)[0]
        if guard_status["status"] != "absent":
            result["unlock_guard"] = guard_status
        return result
    try:
        descriptor = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        state = _inspect(guard)[0]
        detail = state["status"] + (f", PID {state['pid']}" if "pid" in state else "")
        raise WorkflowError(f"Hay otra recuperación de bloqueo en curso o pendiente [{detail}]") from exc
    identity = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            stream.write(f"{os.getpid()}\n\n{uuid.uuid4().hex}\n{host_fingerprint()}\n")
        result, owner, data = _inspect(lock)
        if result["status"] == "absent":
            return result
        if result["status"] != "stale":
            raise WorkflowError("Solo se puede retirar un bloqueo local cuyo proceso haya terminado")
        current, current_owner, current_data = _inspect(lock)
        if (current["status"] != "stale" or current_owner is None or owner is None
                or not os.path.samestat(owner, current_owner) or data != current_data):
            raise WorkflowError("El bloqueo cambió durante la recuperación")
        lock.unlink()
        return {**result, "status": "removed"}
    finally:
        try:
            if os.path.samestat(identity, guard.lstat()):
                guard.unlink()
        except FileNotFoundError:
            pass
