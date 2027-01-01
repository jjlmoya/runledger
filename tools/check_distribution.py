"""Check the built wheel and source distribution, optionally running source tests."""

import argparse
import ast
import configparser
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from email.policy import default
from pathlib import Path, PurePosixPath


def package_version(source: bytes) -> str:
    """Read the literal version without executing package code."""
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__"
                                                for target in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, str) and value:
                return value
    raise SystemExit("Package version is missing")


def metadata_fields(source: bytes) -> tuple[str | None, str | None, str | None]:
    metadata = BytesParser(policy=default).parsebytes(source)
    return metadata["Name"], metadata["Version"], metadata["Requires-Python"]


def discovery_metadata(source: bytes) -> tuple:
    """Check that package listings retain useful descriptions and project links."""
    metadata = BytesParser(policy=default).parsebytes(source)
    summary = metadata["Summary"]
    keywords = tuple(sorted(filter(None, (metadata["Keywords"] or "").split(","))))
    classifiers = tuple(sorted(metadata.get_all("Classifier", [])))
    urls = tuple(sorted(metadata.get_all("Project-URL", [])))
    expected_urls = {
        "Homepage, https://jjlmoya.github.io/runledger/",
        "Repository, https://github.com/jjlmoya/runledger",
        "Documentation, https://github.com/jjlmoya/runledger/blob/main/docs/quickstart.md",
        "Issues, https://github.com/jjlmoya/runledger/issues",
        "Changelog, https://github.com/jjlmoya/runledger/blob/main/CHANGELOG.md",
    }
    if (not summary or not {"python", "workflow", "csv", "caching"} <= set(keywords)
            or "Programming Language :: Python :: 3" not in classifiers
            or not expected_urls <= set(urls)):
        raise ValueError("Distribution discovery metadata is incomplete")
    return summary, keywords, classifiers, urls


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
        required = {"runledger/__init__.py", "runledger/junit.py", "runledger/pins.py", "runledger/run_summary.py",
                    "runledger/path_patterns.py", "runledger/csv_report.py", "runledger/csv_inspect.py",
                    "runledger/workflow.schema.json", "runledger/events.schema.json", "runledger/watch.schema.json", "runledger/python_inputs.py",
                    "runledger/dashboard_assets/index.html", "runledger/dashboard_assets/dashboard.js",
                    "runledger/dashboard_assets/dashboard.css", "runledger/demo_tasks.py",
                    "runledger/templates/failure-recovery/workflow.json", "runledger/templates/failure-recovery/process.py",
                    "runledger/templates/failure-recovery/rules.json", "runledger/templates/failure-recovery/sales.csv",
                    "runledger/templates/inventory/workflow.json", "runledger/templates/inventory/inventory.py",
                    "runledger/templates/inventory/receipts/day-01.csv", "runledger/templates/inventory/receipts/day-02.csv",
                    "runledger/templates/inventory/receipts/drafts/unapproved.csv"}
        if not required <= set(wheel.namelist()):
            raise SystemExit("Wheel is missing runtime files")
        metadata_paths = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
        if len(metadata_paths) != 1:
            raise SystemExit("Wheel must contain exactly one metadata file")
        wheel_source = wheel.read(metadata_paths[0])
        wheel_metadata = metadata_fields(wheel_source)
        wheel_discovery = discovery_metadata(wheel_source)
        wheel_version = package_version(wheel.read("runledger/__init__.py"))
        entry_path = metadata_paths[0].removesuffix("METADATA") + "entry_points.txt"
        entry_points = configparser.ConfigParser()
        entry_points.read_string(wheel.read(entry_path).decode("utf-8"))
        if entry_points.get("console_scripts", "runledger", fallback=None) != "runledger.cli:main":
            raise SystemExit("Wheel is missing the Runledger console entry point")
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
        required = {"README.md", "LICENSE", "CHANGELOG.md", "pyproject.toml", "MANIFEST.in", "PKG-INFO", "runledger.dev.json",
                    "runledger/__init__.py", "docs/usage.en.md", "docs/screenshots/pins.jpg",
                    "docs/usage.md", "docs/screenshots/timeline.jpg", "examples/basic/workflow.json",
                    "examples/timing-budget/workflow.json", "tests/test_junit.py",
                    "examples/inventory/workflow.json", "examples/inventory/receipts/day-01.csv",
                    "examples/csv-exports/exports/day-01.csv", "examples/csv-exports/new-export.csv",
                    "docs/screenshots/catalog-csv-exports.jpg", "website/use-cases/python-csv-directory-reports.html",
                    "runledger/templates/inventory/workflow.json", "runledger/templates/inventory/inventory.py",
                    "runledger/templates/inventory/receipts/day-01.csv", "runledger/templates/inventory/receipts/day-02.csv",
                    "runledger/templates/inventory/receipts/drafts/unapproved.csv",
                    "examples/monorepo/workflow.json", "examples/monorepo/build.py",
                    "examples/monorepo/services/api/component.json", "examples/monorepo/services/worker/component.json",
                    "examples/failure-recovery/workflow.json", "tests/test_basic_example.py",
                    "tools/check_install.py", "tools/check_distribution.py", "tests/dashboard_live.test.cjs",
                    "tools/release_candidate.py", "tests/test_release_candidate.py", "docs/release-candidates.md",
                    "action.yml", "tools/sync_action.py", ".github/actions/runledger/action.yml", ".github/workflows/tests.yml",
                    "docs/distribution-baseline.json", "tools/distribution_report.py", ".github/workflows/distribution.yml",
                    ".github/ISSUE_TEMPLATE/first-run.md", ".github/ISSUE_TEMPLATE/use-case.md",
                    "docs/search-visibility-baseline.json", "tools/search_visibility.py", "tests/test_search_visibility.py",
                    "docs/search-focus-baseline.json",
                    "tests/test_python_inputs.py", "tests/test_required_globs.py",
                    "tools/check_first_run.py", "tests/test_first_run.py", "tools/check_starters.py", "tests/test_website.py",
                    "tests/test_csv_inspect.py", "tests/test_csv_delimiters.py", "tests/test_init_preview.py", "tools/traffic_report.py",
                    "docs/visuals/cache-journey.svg", "tools/build_cache_illustration.py", "tests/test_cache_illustration.py",
                    "docs/visuals/social-preview.png", "tools/social-preview.html", "tools/build_social_preview.py",
                    "tests/test_social_preview.py",
                    "examples/existing-scripts/scripts/report.py", "examples/existing-scripts/scripts/publish.py",
                    "examples/existing-scripts/data/sales.csv",
                    "docs/screenshots/catalog-existing-scripts.jpg",
                    "tests/test_task_remove.py", "tests/test_task_rename.py", "tests/test_module_scaffold.py",
                    "examples/module-report/src/sales_pipeline/report.py", "examples/module-report/src/sales_pipeline/formatting.py",
                    "examples/module-report/src/sales_pipeline/publish.py", "examples/module-report/data/sales.csv",
                    "docs/screenshots/catalog-module-report.jpg", "website/use-cases/run-python-package-modules.html",
                    ".devcontainer/devcontainer.json", "tools/start_codespace.py", "tests/test_codespace.py",
                    "examples/release-check/workflow.json", "examples/release-check/requirements.txt",
                    "examples/release-check/check_versions.py", "examples/release-check/version_rules.py",
                    ".github/workflows/release-candidate.yml"}
        names = {member.name.removeprefix(root + "/") for member in members}
        if not required <= names:
            raise SystemExit("Source distribution is missing files: " + ", ".join(sorted(required - names)))
        with source.extractfile(root + "/PKG-INFO") as stream:
            source_bytes = stream.read()
            source_metadata = metadata_fields(source_bytes)
            source_discovery = discovery_metadata(source_bytes)
        with source.extractfile(root + "/runledger/__init__.py") as stream:
            source_version = package_version(stream.read())
        with source.extractfile(root + "/CHANGELOG.md") as stream:
            changelog = stream.read().decode("utf-8")
        if (wheel_metadata != source_metadata or wheel_discovery != source_discovery
                or wheel_metadata[0] != "runledger" or not wheel_metadata[2]
                or not wheel_version or wheel_version != source_version or wheel_metadata[1] != source_version):
            raise SystemExit("Distribution metadata and package versions disagree")
        if not re.search(r"^## " + re.escape(source_version) + r"(?:\s|$)", changelog, re.MULTILINE):
            raise SystemExit("Changelog is missing the package version")
        generated = [name for name in names if "__pycache__" in PurePosixPath(name).parts
                     or ".runledger" in PurePosixPath(name).parts
                     or name.startswith(("examples/basic/build/", "examples/inventory/build/", "examples/monorepo/build/",
                                         "examples/timing-budget/build/"))]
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
