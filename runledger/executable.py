"""Resolve task executables using the same rules for hashing and launching."""

from __future__ import annotations

import ntpath
import os
import shutil
from pathlib import Path

from .model import WorkflowError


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
