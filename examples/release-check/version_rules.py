"""Validate release ordering with Python packaging rules."""

from packaging.version import Version


def parse_versions(versions):
    parsed = [Version(value) for value in versions]
    if not parsed or any(left >= right for left, right in zip(parsed, parsed[1:])):
        raise SystemExit("Release versions must be nonempty and strictly increasing")
    return parsed
