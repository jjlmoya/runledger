"""A local content-addressed store for workflow output files."""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from threading import Lock, RLock

from .fingerprint import digest_file
from .model import Workflow, WorkflowError


class ArtifactStore:
    def __init__(self, storage: Path):
        self.root = storage / "objects"
        self._locks_guard = Lock()
        self._locks = {}

    def _object_lock(self, digest: str):
        with self._locks_guard:
            lock = self._locks.get(digest)
            if lock is None:
                lock = self._locks[digest] = RLock()
            return lock

    def _path(self, digest: str) -> Path:
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise WorkflowError("Huella de artefacto no válida")
        shard = self.root / digest[:2]
        target = shard / digest[2:]
        if self.root.is_symlink() or shard.is_symlink() or target.is_symlink():
            raise WorkflowError("El almacén de artefactos contiene un enlace")
        return target

    def contains(self, digest: str) -> bool:
        path = self._path(digest)
        with self._object_lock(digest):
            return path.is_file() and digest_file(path) == digest

    def put(self, source: Path, digest: str) -> None:
        target = self._path(digest)
        with self._object_lock(digest):
            if self.contains(digest):
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            self._copy_verified(source, target, digest, 0o600)

    def restore(self, digest: str, destination: Path, mode: int = 0o644) -> None:
        source = self._path(digest)
        with self._object_lock(digest):
            if not self.contains(digest):
                raise WorkflowError(f"Artefacto ausente o dañado: {digest}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            self._copy_verified(source, destination, digest, mode & 0o777)

    @staticmethod
    def _copy_verified(source: Path, destination: Path, digest: str, mode: int) -> None:
        descriptor, filename = tempfile.mkstemp(dir=destination.parent)
        temporary = Path(filename)
        try:
            with os.fdopen(descriptor, "wb") as output, source.open("rb") as stream:
                shutil.copyfileobj(stream, output)
            if digest_file(temporary) != digest:
                raise WorkflowError("El contenido cambió durante la copia del artefacto")
            temporary.chmod(stat.S_IMODE(mode))
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def capture_outputs(store: ArtifactStore, workflow: Workflow, outputs: dict[str, str]) -> dict[str, int]:
    modes = {}
    for name, digest in outputs.items():
        path = workflow.path(name)
        modes[name] = path.stat().st_mode & 0o777
        store.put(path, digest)
    return modes


def _restore_destinations(workflow: Workflow, outputs: dict[str, str]) -> dict[str, Path]:
    destinations = {}
    for name in outputs:
        destination = workflow.path(name)
        logical = workflow.root / name
        current = logical
        while current != workflow.root:
            if current.is_symlink():
                raise WorkflowError(f"No se restaura sobre enlaces: {name}")
            current = current.parent
        if destination.exists() and not destination.is_file():
            raise WorkflowError(f"El destino no es un archivo: {name}")
        destinations[name] = destination
    return destinations


def prepare_restore(store: ArtifactStore, workflow: Workflow, outputs: dict[str, str],
                    modes: dict[str, int] | None) -> dict[str, Path] | None:
    """Check restore destinations and objects without writing any files."""
    if modes is None or set(modes) != set(outputs):
        return None
    destinations = _restore_destinations(workflow, outputs)
    if not all(store.contains(digest) for digest in outputs.values()):
        return None
    return destinations


def restore_outputs(store: ArtifactStore, workflow: Workflow, outputs: dict[str, str],
                    modes: dict[str, int] | None) -> bool:
    """Stage every verified object before replacing any destination."""
    destinations = prepare_restore(store, workflow, outputs, modes)
    if destinations is None:
        return False
    staged = {}
    try:
        for name, destination in destinations.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor, filename = tempfile.mkstemp(prefix=".runledger-restore-", dir=destination.parent)
            os.close(descriptor)
            staged[name] = Path(filename)
            store.restore(outputs[name], staged[name], modes[name])
        # Check paths again after copying, before publishing any staged files.
        if _restore_destinations(workflow, outputs) != destinations:
            raise WorkflowError("Los destinos cambiaron durante la restauración")
        for name, destination in destinations.items():
            os.replace(staged[name], destination)
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
    return True
