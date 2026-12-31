"""Create and verify checksummed Runledger release candidate artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from email.parser import BytesParser
from email.policy import default
from pathlib import Path

_COMMIT = re.compile(r"[0-9a-f]{40}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+!_-]*")
_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+!_-]*")
_MANIFEST = "candidate.json"
_SUMS = "SHA256SUMS"


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def distributions(directory: Path, *, sealed: bool) -> tuple[str, list[dict]]:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected a regular candidate directory")
    entries = list(directory.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in entries):
        raise ValueError("Candidate entries must be regular files")
    names = {path.name for path in entries}
    if sealed:
        if not {_MANIFEST, _SUMS} <= names:
            raise ValueError("Candidate manifest or checksums are missing")
        names -= {_MANIFEST, _SUMS}
    wheels = [name for name in names if name.endswith(".whl")]
    sources = [name for name in names if name.endswith(".tar.gz")]
    if len(names) != 2 or len(wheels) != 1 or len(sources) != 1 or any(not _FILENAME.fullmatch(n) for n in names):
        raise ValueError("Expected exactly one wheel and one source distribution")
    with zipfile.ZipFile(directory / wheels[0]) as wheel:
        metadata = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise ValueError("Expected one wheel metadata file")
        fields = BytesParser(policy=default).parsebytes(wheel.read(metadata[0]))
    version = fields["Version"]
    if (fields["Name"] != "runledger" or not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not wheels[0].startswith(f"runledger-{version}-")
            or sources[0] != f"runledger-{version}.tar.gz"):
        raise ValueError("Distribution filenames and metadata disagree")
    files = [{"name": name, "size": (directory / name).stat().st_size, "sha256": digest(directory / name)}
             for name in sorted(names)]
    return version, files


def manifest(directory: Path, commit: str, *, sealed: bool) -> dict:
    if not _COMMIT.fullmatch(commit):
        raise ValueError("Expected a full lowercase Git commit SHA")
    version, files = distributions(directory, sealed=sealed)
    return {"format": 1, "project": "runledger", "version": version, "commit": commit, "files": files}


def checksums(directory: Path, files: list[dict]) -> str:
    names = sorted([item["name"] for item in files] + [_MANIFEST])
    return "".join(f"{digest(directory / name)}  {name}\n" for name in names)


def check_distributions(directory: Path) -> None:
    subprocess.run([sys.executable, str(Path(__file__).with_name("check_distribution.py")), str(directory)],
                   check=True)


def create(directory: Path, commit: str) -> None:
    data = manifest(directory, commit, sealed=False)
    check_distributions(directory)
    created = []
    try:
        with (directory / _MANIFEST).open("x", encoding="utf-8", newline="\n") as stream:
            created.append(directory / _MANIFEST)
            stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        with (directory / _SUMS).open("x", encoding="utf-8", newline="\n") as stream:
            created.append(directory / _SUMS)
            stream.write(checksums(directory, data["files"]))
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def verify(directory: Path, expected_commit: str | None = None) -> None:
    # Read only regular files, and derive filenames from the directory itself.
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Expected a regular candidate directory")
    for name in (_MANIFEST, _SUMS):
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Candidate manifest or checksums are missing")
    data = json.loads((directory / _MANIFEST).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("commit"), str):
        raise ValueError("Invalid candidate manifest")
    if expected_commit is not None and data["commit"] != expected_commit:
        raise ValueError("Candidate commit does not match the expected commit")
    actual = manifest(directory, data["commit"], sealed=True)
    if data != actual:
        raise ValueError("Candidate manifest does not match the distributions")
    if (directory / _SUMS).read_text(encoding="utf-8") != checksums(directory, actual["files"]):
        raise ValueError("Candidate checksums do not match")
    check_distributions(directory)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("create", "verify"):
        sub = commands.add_parser(command)
        sub.add_argument("directory", type=Path)
        sub.add_argument("--commit", required=command == "create", help="Full expected Git commit SHA")
    args = parser.parse_args()
    try:
        if args.command == "create":
            create(args.directory, args.commit)
        else:
            verify(args.directory, args.commit)
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Candidate {args.command} failed: {exc}\n")
    print(f"Candidate {args.command} succeeded")


if __name__ == "__main__":
    main()
