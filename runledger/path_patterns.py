"""Shared, standalone project-relative path matching and traversal."""

from __future__ import annotations

from fnmatch import fnmatchcase
import os
from pathlib import Path
import re


def valid_pattern(pattern: str) -> bool:
    parts = pattern.split("/")
    return (bool(pattern) and "\\" not in pattern and "\0" not in pattern
            and not re.match(r"^[A-Za-z]:", pattern)
            and all(part.casefold() not in (".git", ".runledger") for part in parts)
            and all(part not in ("", ".", "..") and ("**" not in part or part == "**") for part in parts))


def _match(pattern: str, path: str, *, prefix: bool = False) -> bool:
    parts, names = pattern.split("/"), path.split("/")
    if "**" not in parts:
        return (len(names) <= len(parts) if prefix else len(names) == len(parts)) and all(
            fnmatchcase(name, part) for name, part in zip(names, parts))

    # Track reachable pattern positions iteratively so deeply nested patterns
    # cannot exhaust the Python call stack. A ** can also consume no segments.
    def closure(positions: set[int]) -> set[int]:
        pending = list(positions)
        while pending:
            i = pending.pop()
            if i < len(parts) and parts[i] == "**" and i + 1 not in positions:
                positions.add(i + 1)
                pending.append(i + 1)
        return positions

    positions = closure({0})
    for name in names:
        following = set()
        for i in positions:
            if i < len(parts):
                if parts[i] == "**":
                    following.add(i)
                elif fnmatchcase(name, parts[i]):
                    following.add(i + 1)
        if not following:
            return False
        positions = closure(following)
    return bool(positions) if prefix else len(parts) in positions


def matches_pattern(pattern: str, path: str) -> bool:
    return (all(part.casefold() not in (".git", ".runledger") for part in path.split("/"))
            and _match(pattern, path))


def matches_input(patterns: tuple[str, ...] | list[str], excludes: tuple[str, ...] | list[str], path: str) -> bool:
    return (any(matches_pattern(pattern, path) for pattern in patterns)
            and not any(matches_pattern(pattern, path) for pattern in excludes))


def unmatched_patterns(patterns: tuple[str, ...], paths: tuple[str, ...] | set[str]) -> tuple[str, ...]:
    """Find patterns with no matches among already filtered input files."""
    return tuple(pattern for pattern in patterns if not any(matches_pattern(pattern, path) for path in paths))


def matching_names(root: Path, patterns: tuple[str, ...] | list[str],
                   excludes: tuple[str, ...] | list[str]):
    """Yield matching names without traversing symlink directories."""
    if not patterns:
        return
    if any(not valid_pattern(pattern) for pattern in (*patterns, *excludes)):
        raise ValueError("Invalid input pattern")
    def failed(error: OSError) -> None:
        raise error

    def ordinary_directory(path) -> bool:
        try:
            return not path.is_symlink() and path.resolve() == path
        except (OSError, RuntimeError):
            return False

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=failed):
        base = os.path.relpath(directory, root)
        prefix = "" if base == "." else base.replace(os.sep, "/") + "/"
        dirs[:] = [name for name in dirs if name.casefold() not in (".git", ".runledger")
                   and ordinary_directory(root / (prefix + name))
                   and not any(pattern.split("/")[-1] == "**" and matches_pattern(pattern, prefix + name)
                               for pattern in excludes)
                   and any(_match(pattern, prefix + name, prefix=True) for pattern in patterns)]
        for name in files:
            relative = prefix + name
            if matches_input(patterns, excludes, relative):
                yield relative
