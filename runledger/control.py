"""Cooperative cancellation of a specific active workspace run."""

from __future__ import annotations

import os
import time
from pathlib import Path
from threading import Event, Lock
from typing import Any, Callable

from .model import WorkflowError
from .storage import host_fingerprint, show_run, storage_path


def interruption_description(reason: Any, language: str) -> str | None:
    """Describe known interruption reasons without displaying arbitrary record text."""
    labels = {
        "run_timeout": ("Límite global agotado", "Run time limit reached"),
        "cancel_requested": ("Cancelación solicitada", "Cancellation requested"),
        "abandoned_run": ("Ejecución abandonada", "Abandoned run"),
        "workflow_changed": ("El archivo del flujo cambió", "Workflow file changed"),
        "outputs_changed": ("Las salidas cambiaron antes de cerrar la ejecución", "Outputs changed before the run finished"),
        "fingerprint_unverified": ("No se pudieron verificar las huellas finales", "Final task fingerprints could not be verified"),
    }
    return labels[reason][1 if language == "en" else 0] if isinstance(reason, str) and reason in labels else None


class RunCancelled(WorkflowError):
    def __init__(self, reason: str | None = None) -> None:
        super().__init__("Tiempo límite de ejecución agotado" if reason == "run_timeout" else
                         "El archivo del flujo cambió" if reason == "workflow_changed" else "Ejecución cancelada")


class Cancellation:
    def __init__(self, request: Path, *, timeout: float | None = None, external: Event | None = None,
                 source_check: Callable[[], bool] | None = None) -> None:
        self.request = request
        self.event = Event()
        self.external = external
        self.deadline = time.monotonic() + timeout if timeout is not None else None
        self.reason: str | None = None
        self.lock = Lock()
        self.source_check = source_check
        self.source_lock = Lock()
        self.next_source_check = 0.0

    def check_source(self, *, force: bool = False) -> None:
        """Stop when the loaded workflow no longer matches its source file."""
        if self.source_check is None or self.event.is_set():
            return
        with self.source_lock:
            now = time.monotonic()
            if not force and now < self.next_source_check:
                return
            self.next_source_check = now + 0.25
            if not self.source_check():
                self.set("workflow_changed")

    def set(self, reason: str = "cancel_requested") -> None:
        with self.lock:
            if not self.event.is_set():
                self.reason = reason
                self.event.set()

    def is_set(self) -> bool:
        if not self.event.is_set():
            if self.external is not None and self.external.is_set():
                self.set("cancel_requested")
            elif not self.request.is_symlink() and self.request.is_file():
                self.set("cancel_requested")
            elif self.deadline is not None and time.monotonic() >= self.deadline:
                self.set("run_timeout")
            else:
                self.check_source()
        return self.event.is_set()

    def wait(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not self.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self.event.wait(min(0.1, remaining))
        return True


def process_state(pid: int) -> str:
    """Return alive, dead or unknown without signaling the process."""
    if not 0 < pid < 2 ** 32:
        return "unknown"
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return "dead" if ctypes.get_last_error() == 87 else "unknown"  # ERROR_INVALID_PARAMETER
        try:
            result = kernel.WaitForSingleObject(handle, 0)
            return "alive" if result == 0x00000102 else "dead" if result == 0 else "unknown"
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "dead"
    except (PermissionError, OverflowError, OSError):
        return "unknown"
    return "alive"


def _process_alive(pid: int) -> bool:
    return process_state(pid) == "alive"


def cancel_run(identifier: str, root: str | Path = ".") -> dict[str, Any]:
    """Request cancellation only for the run that owns the workspace lock."""
    record = show_run(identifier, root)
    run_id = record["id"]
    if record["status"] != "running":
        raise WorkflowError("La ejecución ya terminó")
    storage = storage_path(Path(root))
    lock = storage / "lock"
    try:
        if lock.is_symlink():
            raise WorkflowError("El bloqueo activo no es válido")
        owner = lock.read_text(encoding="utf-8").splitlines()
        if (len(owner) not in (2, 3, 4) or owner[1] != run_id
                or not owner[0].isascii() or not owner[0].isdigit()
                or (len(owner) >= 3 and (len(owner[2]) != 32 or any(c not in "0123456789abcdef" for c in owner[2])))
                or (len(owner) == 4 and owner[3] != host_fingerprint())):
            raise WorkflowError("La ejecución no posee el bloqueo activo")
        if not _process_alive(int(owner[0])):
            raise WorkflowError("El proceso que posee el bloqueo ya no está disponible")
    except (OSError, UnicodeError) as exc:
        raise WorkflowError("No se pudo comprobar el bloqueo activo") from exc
    request = storage / "runs" / run_id / "cancel.request"
    try:
        descriptor = os.open(request, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if request.is_symlink() or not request.is_file():
            raise WorkflowError("La solicitud de cancelación no es válida")
    else:
        os.close(descriptor)
    return {"id": run_id, "status": "requested"}
