"""Check the built wheel and source distribution, optionally running source tests."""

import argparse
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--test-source", action="store_true")
    args = parser.parse_args()
    wheels = list(args.directory.glob("*.whl"))
    sources = list(args.directory.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1:
        raise SystemExit("Expected one wheel and one source distribution")
    with zipfile.ZipFile(wheels[0]) as wheel:
        required = {"runledger/workflow.schema.json", "runledger/events.schema.json",
                    "runledger/dashboard_assets/index.html", "runledger/dashboard_assets/dashboard.js",
                    "runledger/dashboard_assets/dashboard.css", "runledger/demo_tasks.py"}
        if not required <= set(wheel.namelist()):
            raise SystemExit("Wheel is missing runtime files")
    with tarfile.open(sources[0], "r:gz") as source:
        members = source.getmembers()
        paths = [PurePosixPath(member.name) for member in members]
        roots = {path.parts[0] for path in paths if path.parts}
        if (len(roots) != 1 or len({str(path) for path in paths}) != len(paths)
                or any(not (member.isfile() or member.isdir()) or path.is_absolute()
                       or any(part in ("", ".", "..") or "\\" in part or ":" in part for part in path.parts)
                       for member, path in zip(members, paths))):
            raise SystemExit("Unsafe source distribution paths")
        root = roots.pop()
        required = {"README.md", "LICENSE", "pyproject.toml", "MANIFEST.in", "docs/usage.en.md",
                    "docs/usage.md", "docs/screenshots/timeline.jpg", "examples/basic/workflow.json",
                    "examples/inventory/workflow.json", "examples/inventory/receipts/day-01.csv",
                    "examples/monorepo/workflow.json", "examples/monorepo/build.py",
                    "examples/monorepo/services/api/component.json", "examples/monorepo/services/worker/component.json",
                    "tools/check_install.py", "tools/check_distribution.py", "tests/dashboard_live.test.cjs",
                    ".github/actions/runledger/action.yml", ".github/workflows/tests.yml"}
        names = {member.name.removeprefix(root + "/") for member in members}
        if not required <= names:
            raise SystemExit("Source distribution is missing files: " + ", ".join(sorted(required - names)))
        generated = [name for name in names if "__pycache__" in PurePosixPath(name).parts
                     or ".runledger" in PurePosixPath(name).parts
                     or name.startswith(("examples/basic/build/", "examples/inventory/build/", "examples/monorepo/build/"))]
        if generated:
            raise SystemExit("Source distribution contains generated files: " + ", ".join(sorted(generated)))
        if args.test_source:
            with tempfile.TemporaryDirectory(prefix="runledger-sdist-") as scratch:
                for member, path in zip(members, paths):
                    destination = Path(scratch).joinpath(*path.parts)
                    if member.isdir():
                        destination.mkdir(parents=True, exist_ok=True)
                    else:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        with source.extractfile(member) as stream, destination.open("xb") as output:
                            shutil.copyfileobj(stream, output)
                subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                               cwd=Path(scratch) / root, check=True)
    print("Distribuciones verificadas")


if __name__ == "__main__":
    main()
