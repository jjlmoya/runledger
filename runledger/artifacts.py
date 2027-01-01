"""A local content-addressed store for workflow output files."""

from __future__ import annotations

import hashlib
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

    def read_verified(self, digest: str, *, max_bytes: int) -> bytes | None:
        """Read a bounded object only if its contents match the requested digest."""
        path = self._path(digest)
        with self._object_lock(digest):
            if not path.is_file():
                return None
            with path.open("rb") as source:
                data = source.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise WorkflowError("El artefacto supera el tamaño permitido")
            return data if hashlib.sha256(data).hexdigest() == digest else None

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


def _destination_identity(path: Path) -> tuple[int, ...] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise WorkflowError(f"El destino cambió durante la restauración: {path.name}")
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _destination_snapshot(path: Path) -> tuple[tuple[int, ...], str] | None:
    """Identify a regular destination and its contents without accepting links."""
    before = _destination_identity(path)
    if before is None:
        return None
    digest = digest_file(path)
    if before != _destination_identity(path):
        raise WorkflowError(f"El destino cambió durante la restauración: {path.name}")
    return before, digest


def _same_moved_destination(before: tuple[tuple[int, ...], str],
                            after: tuple[tuple[int, ...], str] | None) -> bool:
    # Renaming may update ctime. The file identity, mode, size, mtime and
    # contents must still match the destination observed before staging.
    return after is not None and before[0][:-1] == after[0][:-1] and before[1] == after[1]


def _publish_staged(staged: dict[str, Path], destinations: dict[str, Path],
                    originals: dict[str, tuple[tuple[int, ...], str] | None]) -> None:
    """Replace outputs, recovering originals if a later replacement fails."""
    backups: dict[str, Path | None] = {}
    published: dict[str, os.stat_result] = {}
    try:
        for name, destination in destinations.items():
            expected = originals[name]
            if _destination_identity(destination) != (expected[0] if expected is not None else None):
                raise WorkflowError(f"El destino cambió durante la restauración: {name}")
            backup = None
            if originals[name] is not None:
                descriptor, filename = tempfile.mkstemp(prefix=".runledger-backup-", dir=destination.parent)
                os.close(descriptor)
                backup = Path(filename)
                try:
                    os.replace(destination, backup)
                except BaseException:
                    backup.unlink(missing_ok=True)
                    raise
            backups[name] = backup
            if backup is not None and not _same_moved_destination(originals[name], _destination_snapshot(backup)):
                raise WorkflowError(f"El destino cambió durante la restauración: {name}")
            if destination.exists() or destination.is_symlink():
                raise WorkflowError(f"El destino cambió durante la restauración: {name}")
            identity = staged[name].stat()
            os.replace(staged[name], destination)
            published[name] = identity
    except BaseException as exc:
        recovery_errors = []
        for name, backup in reversed(list(backups.items())):
            destination = destinations[name]
            try:
                if name in published:
                    current = destination.lstat()
                    if (not os.path.samestat(published[name], current) or current.st_size != published[name].st_size
                            or current.st_mtime_ns != published[name].st_mtime_ns):
                        raise OSError("El destino cambió durante la restauración")
                elif backup is not None and (destination.exists() or destination.is_symlink()):
                    raise OSError("El destino cambió durante la restauración")
                if backup is not None:
                    os.replace(backup, destination)
                elif name in published:
                    destination.unlink()
            except OSError:
                recovery_errors.append(f"{name} (copia: {backup})" if backup else name)
        if recovery_errors:
            raise WorkflowError("No se pudo revertir la restauración: " + ", ".join(recovery_errors)) from exc
        raise
    else:
        for backup in backups.values():
            if backup is not None:
                backup.unlink(missing_ok=True)


def restore_outputs(store: ArtifactStore, workflow: Workflow, outputs: dict[str, str],
                    modes: dict[str, int] | None) -> bool:
    """Stage every verified object before replacing any destination."""
    destinations = prepare_restore(store, workflow, outputs, modes)
    if destinations is None:
        return False
    originals = {name: _destination_snapshot(path) for name, path in destinations.items()}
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
        _publish_staged(staged, destinations, originals)
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
    return True
