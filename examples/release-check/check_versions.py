"""Check release ordering using the Python packaging version rules."""

import json
from pathlib import Path

from version_rules import parse_versions


versions = json.loads(Path("versions.json").read_text(encoding="utf-8"))
parsed = parse_versions(versions)

Path("build").mkdir(exist_ok=True)
Path("build/releases.md").write_text(
    "# Release history\n\n" + "".join(f"- {version}\n" for version in parsed), encoding="utf-8"
)
