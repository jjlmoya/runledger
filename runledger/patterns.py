"""Project-relative input patterns with deterministic, symlink-safe traversal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .path_patterns import (_match, matching_names, matches_input, matches_pattern,
                            unmatched_patterns, valid_pattern)

if TYPE_CHECKING:
    from .model import Workflow


def _matching_names(workflow: Workflow, patterns: tuple[str, ...] | list[str],
                    excludes: tuple[str, ...] | list[str]):
    from .model import WorkflowError

    if any(not valid_pattern(pattern) for pattern in (*patterns, *excludes)):
        raise WorkflowError("Patrón de entrada no válido")
    return matching_names(workflow.root, patterns, excludes)


def expand_patterns(workflow: Workflow, patterns: tuple[str, ...] | list[str],
                    excludes: tuple[str, ...] | list[str] = (), *,
                    available_paths: set[str] | None = None) -> tuple[str, ...]:
    """List matching regular files without traversing symlink directories."""
    from .model import _path_key

    found = set()
    for relative in _matching_names(workflow, patterns, excludes):
        path = workflow.path(relative)
        if path.is_file() or (available_paths and _path_key(path) in available_paths):
            found.add(relative)
    return tuple(sorted(found))


def linked_input_targets(workflow: Workflow, patterns: tuple[str, ...],
                         excludes: tuple[str, ...]) -> set[str]:
    """Find resolved targets of matching links, including links to deleted files."""
    from .model import WorkflowError, _path_key

    targets = set()
    for name in _matching_names(workflow, patterns, excludes):
        if not (workflow.root / name).is_symlink():
            continue
        try:
            targets.add(_path_key(workflow.path(name)))
        except WorkflowError:
            # An unrelated external link must not prevent a Git impact query.
            continue
    return targets
