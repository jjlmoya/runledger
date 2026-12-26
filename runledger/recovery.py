"""Finalize an abandoned run without inventing task results."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import uuid
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from .events import make_event, validate_journal
from .locks import inspect_lock
from .model import WorkflowError
from .storage import now, run_lock, show_run, storage_path, write_json


def _replace_bytes(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _save_original_journal(path: Path, data: bytes) -> None:
    """Keep the original bytes before replacing a journal with a torn tail."""
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise WorkflowError("La copia del historial original ya existe y no coincide")
        return
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _commit_recovery(directory: Path, journal: Path, record: dict[str, Any],
                     original: dict[str, Any], events: list[dict[str, Any]], *, staged: bool) -> None:
    # The marker lets a subsequent recovery finish if the process stops
    # between the two atomic replacements.
    write_json(directory / "record.json", record)
    try:
        data = b"".join((json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
                        for event in events)
        _replace_bytes(journal, data)
    except BaseException:
        if not staged:
            write_json(directory / "record.json", original)
        raise


def recover_run(identifier: str, root: str | Path = ".", *, apply: bool = False,
                discard_torn_tail: bool = False) -> dict[str, Any]:
    """Preview or finalize an abandoned run after its workspace lock is removed."""
    storage = storage_path(Path(root))
    if not apply and inspect_lock(root)["status"] != "absent":
        raise WorkflowError("Retira primero el bloqueo abandonado confirmado con unlock")
    if apply and not storage.exists():
        raise WorkflowError("No hay historial local para recuperar")
    with run_lock(storage) if apply else nullcontext():
        original = show_run(identifier, root)
        marker = original.get("recovery")
        already_staged = (isinstance(marker, dict) and marker.get("reason") in ("abandoned_run", "unsealed_run")
                          and original["status"] != "running")
        record = copy.deepcopy(original)
        directory = storage / "runs" / record["id"]
        journal = directory / "events.jsonl"
        if record.get("events_file") != "events.jsonl" or journal.is_symlink() or not journal.is_file():
            raise WorkflowError("Falta un historial de eventos válido para recuperar la ejecución")
        discarded = 0
        try:
            original_bytes = journal.read_bytes()
            lines = original_bytes.split(b"\n")
            if lines[-1] == b"":
                lines.pop()
            elif discard_torn_tail:
                try:
                    json.loads(lines[-1].decode("utf-8"))
                except (ValueError, UnicodeError):
                    discarded = len(lines.pop())
            events = [json.loads(line.decode("utf-8")) for line in lines]
        except (OSError, ValueError, UnicodeError) as exc:
            raise WorkflowError("No se pudo leer el historial de eventos") from exc
        if not events or not all(isinstance(event, dict) for event in events):
            raise WorkflowError("El historial de eventos no es válido")
        if discarded:
            record["recovery_original_journal_sha256"] = hashlib.sha256(original_bytes).hexdigest()

        def commit(events_to_write: list[dict[str, Any]]) -> None:
            if discarded:
                _save_original_journal(directory / "events.pre-recovery.jsonl", original_bytes)
            _commit_recovery(directory, journal, record, original, events_to_write, staged=already_staged)

        def outcome(status: str, tasks: list[str]) -> dict[str, Any]:
            return {"status": status, "run_id": record["id"], "tasks": tasks,
                    **({"discarded_event_bytes": discarded, "original_journal": "events.pre-recovery.jsonl"}
                       if discarded else {})}
        if already_staged:
            try:
                validate_journal(events, record)
            except WorkflowError:
                pass  # A previous recovery stopped after writing the record.
            else:
                if discarded:
                    if apply:
                        commit(events)
                    return outcome("recovered" if apply else "recoverable", [])
                return {"status": "already_recovered", "run_id": record["id"], "tasks": []}
        if any(event.get("event") == "run_finished" for event in events):
            raise WorkflowError("El historial ya contiene un evento final incoherente")
        unsealed = (already_staged and marker["reason"] == "unsealed_run") or (
            not already_staged and original["status"] != "running")
        if unsealed:
            try:
                finished_at = datetime.fromisoformat(record["finished_at"])
                started_at = datetime.fromisoformat(record["started_at"])
                statuses = {task["status"] for task in record["tasks"]}
                if (finished_at.utcoffset() is None or started_at.utcoffset() is None or finished_at < started_at
                        or "running" in statuses
                        or (record["status"] == "succeeded" and statuses - {"succeeded", "cached", "restored", "resumed"})
                        or (record["status"] == "failed" and "failed" not in statuses)):
                    raise ValueError("invalid final record")
            except (KeyError, TypeError, ValueError) as exc:
                raise WorkflowError("El registro final no es válido para recuperación") from exc
            record["recovery"] = {"reason": "unsealed_run"}
            events.append(make_event("run_finished", record["id"], status=record["status"]))
            validate_journal(events, record)
            if apply:
                commit(events)
            return outcome("recovered" if apply else "recoverable", [])
        started = {event.get("task") for event in events if event.get("event") == "task_started"
                   and isinstance(event.get("task"), str)}
        finished = {event.get("task") for event in events if event.get("event") == "task_finished"
                    and isinstance(event.get("task"), str)}
        changed = []
        for task in record["tasks"]:
            name = task["name"]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
                raise WorkflowError("Nombre de tarea no válido para recuperación")
            if task["status"] == "running":
                task["status"] = "interrupted" if name in started else "skipped"
                task["returncode"] = None
                task["elapsed_seconds"] = None
                changed.append(name)
                for stream in ("stdout", "stderr"):
                    path = directory / f"{name}.{stream}"
                    if path.is_symlink() or (path.exists() and not path.is_file()):
                        raise WorkflowError("Registro de salida no válido")
                    if path.is_file():
                        task[stream] = path.name
            if name not in finished:
                events.append(make_event("task_finished", record["id"], task=name, status=task["status"],
                                         elapsed_seconds=task.get("elapsed_seconds"), returncode=task.get("returncode")))
        record.update(status="interrupted", interruption="abandoned_run", recovery={"reason": "abandoned_run"})
        if not already_staged:
            record["finished_at"] = now()
        events.append(make_event("run_finished", record["id"], status="interrupted"))
        validate_journal(events, record)
        if apply:
            commit(events)
        return outcome("recovered" if apply else "recoverable", changed)
