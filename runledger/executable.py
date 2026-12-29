"""Resolve task executables using the same rules for hashing and launching."""

from __future__ import annotations

import ntpath
import os
import re
import shutil
from pathlib import Path

from .model import WorkflowError, _path_key


class UnavailableExecutable(WorkflowError):
    """A task executable could not be resolved before launch."""

    def __init__(self, name: str):
        super().__init__("Ejecutable no encontrado o no ejecutable")
        self.label = executable_label(name)


def executable_label(name: str) -> str | None:
    """Return a safe executable basename for local diagnostics."""
    label = ntpath.basename(name)
    return label if re.fullmatch(r"[A-Za-z0-9._+-]{1,255}", label) and label not in (".", "..") else None


def executable_path_keys(root: Path, name: str, env: dict[str, str]) -> set[str]:
    """Return possible executable paths, including files that do not exist yet."""
    windows = os.name == "nt"
    has_directory = ntpath.dirname(name) if windows else os.path.dirname(name)
    separator = ";" if windows else os.pathsep
    bases = [root / name] if has_directory else [root / entry / name
             for entry in env.get("PATH", os.defpath).split(separator)]
    extensions = [ext for ext in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if ext]
    paths = set()
    for base in bases:
        candidates = [base]
        if windows and base.suffix.casefold() not in {ext.casefold() for ext in extensions}:
            candidates.extend(Path(str(base) + ext) for ext in extensions)
        for candidate in candidates:
            if windows and candidate.suffix.casefold() in (".bat", ".cmd"):
                continue
            try:
                paths.add(_path_key(candidate.resolve()))
            except (OSError, RuntimeError):
                continue
    return paths


def resolve_executable(root: Path, name: str, env: dict[str, str], *,
                       windows: bool | None = None) -> Path | None:
    windows = os.name == "nt" if windows is None else windows
    if not windows:
        if os.path.dirname(name):
            path = root / name
            return path if path.is_file() and os.access(path, os.X_OK) else None
        search = os.pathsep.join(str(root / entry) for entry in env.get("PATH", os.defpath).split(os.pathsep))
        found = shutil.which(name, path=search)
        return Path(found) if found else None

    extensions = [ext for ext in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if ext]
    if ntpath.dirname(name):
        bases = [root / name]
    else:
        bases = [root / entry / name for entry in env.get("PATH", os.defpath).split(";")]
    for base in bases:
        suffix = base.suffix.casefold()
        candidates = [base] if suffix in {ext.casefold() for ext in extensions} else [
            base, *(Path(str(base) + ext) for ext in extensions)
        ]
        for candidate in candidates:
            if candidate.is_file():
                if candidate.suffix.casefold() in (".bat", ".cmd"):
                    raise WorkflowError("Invoca los archivos .bat y .cmd mediante su intérprete explícito")
                return candidate
    return None
