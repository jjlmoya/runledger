"""A local content-addressed store for workflow output files."""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

from .fingerprint import digest_file
from .model import WorkflowError


class ArtifactStore:
    def __init__(self, storage: Path):
        self.root = storage / "objects"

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
        return path.is_file() and digest_file(path) == digest

    def put(self, source: Path, digest: str) -> None:
        target = self._path(digest)
        if self.contains(digest):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        self._copy_verified(source, target, digest, 0o600)

    def restore(self, digest: str, destination: Path, mode: int = 0o644) -> None:
        source = self._path(digest)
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
