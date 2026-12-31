"""Check release ordering using the Python packaging version rules."""

import json
from pathlib import Path

from packaging.version import Version


versions = json.loads(Path("versions.json").read_text(encoding="utf-8"))
parsed = [Version(value) for value in versions]
if not parsed or any(left >= right for left, right in zip(parsed, parsed[1:])):
    raise SystemExit("Release versions must be nonempty and strictly increasing")

Path("build").mkdir(exist_ok=True)
Path("build/releases.md").write_text(
    "# Release history\n\n" + "".join(f"- {version}\n" for version in parsed), encoding="utf-8"
)
