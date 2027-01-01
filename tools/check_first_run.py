"""Exercise the first-run guide with a local wheel or the public website."""

from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

WHEEL_URL = "https://github.com/jjlmoya/runledger/releases/download/v{{VERSION}}/runledger-{{VERSION}}-py3-none-any.whl"
GUIDE_URL = "https://jjlmoya.github.io/runledger/get-started.html"
PUBLIC_WHEEL = re.compile(r"https://github\.com/jjlmoya/runledger/releases/download/v(\d+\.\d+\.\d+)/runledger-\1-py3-none-any\.whl")


class GuideBlocks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks: dict[str, str] = {}
        self.current: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            name = dict(attrs).get("data-guide")
            if name:
                if name in self.blocks:
                    raise ValueError(f"Duplicate guide block: {name}")
                self.current = name
                self.blocks[name] = ""

    def handle_data(self, data):
        if self.current:
            self.blocks[self.current] += data

    def handle_endtag(self, tag):
        if tag == "pre":
            self.current = None


def guide_blocks(source: str | None = None, *, wheel_url: str = WHEEL_URL) -> dict[str, str]:
    parser = GuideBlocks()
    parser.feed(source if source is not None else (ROOT / "website/get-started.html").read_text(encoding="utf-8"))
    expected = {"posix-install", "posix-run", "windows-install", "windows-run"}
    if set(parser.blocks) != expected or any(not block.strip() for block in parser.blocks.values()):
        raise ValueError("First-run guide blocks are missing")
    for platform in ("posix", "windows"):
        if parser.blocks[f"{platform}-install"].count(wheel_url) != 1:
            raise ValueError("Install block must contain the release wheel URL once")
    return parser.blocks


def published_guide() -> tuple[dict[str, str], str, str]:
    """Fetch the deployed guide using the system curl certificate configuration."""
    result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                             "--proto-redir", "=https", "--max-time", "30", "--max-filesize", "1000000", GUIDE_URL],
                            capture_output=True, check=True, timeout=40)
    source = result.stdout.decode("utf-8")
    if "The PyPI package named" not in source or "https://github.com/jjlmoya/runledger/releases/latest" not in source:
        raise ValueError("Published guide must identify the GitHub release and the PyPI name conflict")
    versions = {match[1]: match[0] for match in PUBLIC_WHEEL.finditer(source)}
    if len(versions) != 1:
        raise ValueError("Published guide must reference one matching Runledger release wheel")
    version, wheel_url = next(iter(versions.items()))
    live = guide_blocks(source, wheel_url=wheel_url)
    expected = {name: block.replace("{{VERSION}}", version) for name, block in guide_blocks().items()}
    if live != expected:
        raise ValueError("Published guide commands differ from the checked-in guide")
    # Execute only commands from the checked-in guide after comparing the deployed copy.
    return expected, wheel_url, version


def release_asset(url: str, limit: int) -> bytes:
    """Fetch a bounded release asset over HTTPS using the system certificate store."""
    result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                             "--proto-redir", "=https", "--max-time", "60", "--max-filesize", str(limit), url],
                            capture_output=True, check=True, timeout=70)
    if len(result.stdout) > limit:
        raise ValueError("Release asset exceeds the size limit")
    return result.stdout


def verify_published_wheel(wheel_url: str) -> str:
    """Compare the public wheel with its release checksum before running the guide."""
    if not PUBLIC_WHEEL.fullmatch(wheel_url):
        raise ValueError("Expected a Runledger release wheel URL")
    base, name = wheel_url.rsplit("/", 1)
    sums = release_asset(base + "/SHA256SUMS", 65536).decode("ascii")
    entries = {}
    for line in sums.splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9.+!_-]*)", line)
        if not match or match[2] in entries:
            raise ValueError("Invalid or duplicate release checksum")
        entries[match[2]] = match[1]
    if name not in entries:
        raise ValueError("Wheel checksum is missing")
    actual = hashlib.sha256(release_asset(wheel_url, 20 * 1024 * 1024)).hexdigest()
    if actual != entries[name]:
        raise ValueError("Published wheel checksum does not match")
    return actual


def validate_home_metadata(source: str, version: str) -> dict:
    """Check that the public homepage identifies this project's release."""
    blocks = re.findall(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', source, re.DOTALL)
    if len(blocks) != 1:
        raise ValueError("Homepage must contain one software metadata block")
    metadata = json.loads(blocks[0])
    expected = {
        "@context": "https://schema.org",
        "softwareVersion": version,
        "codeRepository": "https://github.com/jjlmoya/runledger",
        "url": "https://jjlmoya.github.io/runledger/",
        "installUrl": "https://jjlmoya.github.io/runledger/get-started.html",
        "downloadUrl": f"https://github.com/jjlmoya/runledger/releases/download/v{version}/runledger-{version}-py3-none-any.whl",
    }
    if not isinstance(metadata, dict) or any(metadata.get(key) != value for key, value in expected.items()):
        raise ValueError("Homepage software metadata does not match the project release")
    return metadata


def check_dashboard(python: Path, project: Path, cwd: Path, env: dict[str, str]) -> None:
    log = cwd / "dashboard-smoke.log"
    with log.open("wb") as output:
        process = subprocess.Popen([str(python), "-m", "runledger", "dashboard", "--root", str(project),
                                    "--port", "0", "--no-browser"], cwd=cwd,
                                   env={**env, "PYTHONUNBUFFERED": "1"}, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 90
            while True:
                details = log.read_text(encoding="utf-8", errors="replace")
                match = re.search(r"http://127\.0\.0\.1:[0-9]+", details)
                if match:
                    break
                if process.poll() is not None:
                    raise RuntimeError(f"Dashboard exited with {process.returncode}: {details[-2000:]}")
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Dashboard did not start within 90 seconds: {details[-2000:]}")
                time.sleep(0.2)
            with urlopen(match.group() + "/api/state", timeout=10) as response:
                state = json.load(response)
            if not isinstance(state, dict) or not state.get("runs"):
                raise RuntimeError("Dashboard did not expose the new run history")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def check_csv_scaffold(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Create and run a workflow for an existing CSV using the published guide."""
    guide = "use-cases/python-csv-report-automation.html"
    local = GuideBlocks()
    local.feed((ROOT / "website" / guide).read_text(encoding="utf-8"))
    expected = [
        "runledger init . --csv measurements.csv --delimiter auto --group-by service --sum-column latency_ms --language en",
        "runledger run workflow.json report --explain --language en",
        "runledger run workflow.json report --explain --language en",
    ]
    inspection_command = "runledger csv inspect measurements.csv --delimiter auto"
    preview_command = "runledger csv preview measurements.csv --delimiter auto --group-by service --sum-column latency_ms"
    if local.blocks.get("csv-inspect", "").splitlines() != [inspection_command]:
        raise ValueError("CSV inspection guide commands changed")
    if local.blocks.get("csv-scaffold", "").splitlines() != expected:
        raise ValueError("CSV scaffold guide commands changed")
    if local.blocks.get("csv-preview", "").splitlines() != [preview_command]:
        raise ValueError("CSV preview guide commands changed")
    if published:
        from tools.check_starters import fetch
        live = GuideBlocks()
        live.feed(fetch(guide).decode("utf-8"))
        if live.blocks != local.blocks:
            raise ValueError("Published CSV scaffold guide differs from the checkout")
    project = root / "own-csv"
    project.mkdir()
    # Exercise the documented automatic detection with a non-default separator.
    (project / "measurements.csv").write_text("service;latency_ms\napi;12\nworker;8\n", encoding="utf-8")
    inspected = subprocess.run([str(python), "-m", "runledger", *shlex.split(inspection_command)[1:], "--json"],
                               cwd=project, env=env, capture_output=True, check=True, timeout=60)
    inspection = json.loads(inspected.stdout)
    if inspection["delimiter"] != "semicolon":
        raise RuntimeError("CSV inspection did not detect the semicolon separator")
    columns = {column["name"]: column["observed_type"] for column in inspection["columns"]}
    if columns.get("service") != "text" or columns.get("latency_ms") != "numeric":
        raise RuntimeError("Unexpected CSV inspection results")

    def run(command: str) -> None:
        subprocess.run([str(python), "-m", "runledger", *shlex.split(command)[1:]], cwd=project, env=env,
                       capture_output=True, check=True, timeout=60)

    preview = subprocess.run([str(python), "-m", "runledger", *shlex.split(preview_command)[1:]],
                             cwd=project, env=env, capture_output=True, check=True, timeout=60).stdout
    if preview.decode("utf-8").replace("\r\n", "\n").rstrip("\n") != local.blocks.get("csv-preview-output", ""):
        raise RuntimeError("CSV preview differs from the example shown in the guide")
    if {path.name for path in project.iterdir()} != {"measurements.csv"}:
        raise RuntimeError("CSV preview created project files")
    run(expected[0])

    def check_run(status: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(expected[1] if status == "succeeded" else expected[2])
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new CSV scaffold run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if [task["status"] for task in tasks] != [status, status]:
            raise RuntimeError("Unexpected CSV scaffold task states")

    check_run("succeeded")
    if preview.decode("utf-8").replace("\r\n", "\n") != (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("CSV preview differs from the generated report")
    check_run("cached")
    with (project / "measurements.csv").open("a", encoding="utf-8", newline="") as stream:
        stream.write("new-service;10\n")
    check_run("succeeded")
    if "| new-service | 1 | 10 |" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("CSV scaffold report did not include the new row")


def check_csv_exports_starter(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Follow the downloadable CSV exports guide with the installed package."""
    guide = "use-cases/python-csv-directory-reports.html"
    local = GuideBlocks()
    local.feed((ROOT / "website" / guide).read_text(encoding="utf-8"))
    expected = [
        "runledger init . --csv-directory exports --group-by service --sum-column requests --language en",
        "runledger run workflow.json report --explain --language en",
        "runledger run workflow.json report --explain --language en",
    ]
    if local.blocks.get("csv-exports-starter", "").splitlines() != expected:
        raise ValueError("CSV exports guide commands changed")
    if published:
        from tools.check_starters import fetch
        live = GuideBlocks()
        live.feed(fetch(guide).decode("utf-8"))
        if live.blocks != local.blocks:
            raise ValueError("Published CSV exports guide differs from the checkout")
    project = root / "exports-starter"
    for relative in ("exports/day-01.csv", "exports/day-02.csv", "new-export.csv"):
        destination = project / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / "examples/csv-exports" / relative).read_bytes())

    def run(command: str) -> None:
        subprocess.run([str(python), "-m", "runledger", *shlex.split(command)[1:]], cwd=project, env=env,
                       capture_output=True, check=True, timeout=60)

    def check_run(status: str, command: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(command)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new CSV exports starter run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if [task["status"] for task in tasks] != [status, status]:
            raise RuntimeError("Unexpected CSV exports starter task states")

    run(expected[0])
    check_run("succeeded", expected[1])
    check_run("cached", expected[2])
    (project / "new-export.csv").rename(project / "exports/day-03.csv")
    check_run("succeeded", expected[2])
    if "| api | 3 | 295 |" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("CSV exports starter did not include the new export")


def check_csv_globs(python: Path, root: Path, env: dict[str, str]) -> None:
    """Run the nested CSV example from the checked guide."""
    guide = GuideBlocks()
    guide.feed((ROOT / "website/use-cases/python-csv-directory-reports.html").read_text(encoding="utf-8"))
    expected = [
        'runledger init . --csv-glob "exports/**/*.csv" --exclude-glob "exports/**/drafts/**" --group-by service --sum-column requests --language en',
        "runledger run workflow.json report --explain --language en",
        "runledger run workflow.json report --explain --language en",
    ]
    if guide.blocks.get("csv-globs", "").splitlines() != expected:
        raise ValueError("CSV glob guide commands changed")
    project = root / "glob-csv"
    for source, target in (("exports/day-01.csv", "exports/east/day-01.csv"),
                           ("exports/day-02.csv", "exports/west/day-02.csv")):
        destination = project / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / "examples/csv-exports" / source).read_bytes())
    drafts = project / "exports/east/drafts"
    drafts.mkdir()
    (drafts / "ignored.csv").write_text("invalid draft\n", encoding="utf-8")

    def run(command: str) -> None:
        subprocess.run([str(python), "-m", "runledger", *shlex.split(command)[1:]], cwd=project, env=env,
                       capture_output=True, check=True, timeout=60)

    def check_run(status: str, command: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(command)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new CSV glob run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if [task["status"] for task in tasks] != [status, status]:
            raise RuntimeError("Unexpected CSV glob task states")

    run(expected[0])
    check_run("succeeded", expected[1])
    check_run("cached", expected[2])
    (project / "exports/east/new.csv").write_text("service,requests\napi,35\n", encoding="utf-8")
    check_run("succeeded", expected[2])
    if "| api | 3 | 295 |" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("CSV glob report did not include the new export")


def check_csv_directory(python: Path, root: Path, env: dict[str, str]) -> None:
    """Run the directory example after the CSV guide has been checked against the live site."""
    guide = GuideBlocks()
    guide.feed((ROOT / "website/use-cases/python-csv-report-automation.html").read_text(encoding="utf-8"))
    expected = [
        "runledger init . --csv-directory exports --group-by service --sum-column latency_ms --language en",
        "runledger run workflow.json report --explain --language en",
        "runledger run workflow.json report --explain --language en",
    ]
    if guide.blocks.get("csv-directory", "").splitlines() != expected:
        raise ValueError("CSV directory guide commands changed")
    project = root / "directory-csv"
    exports = project / "exports"
    exports.mkdir(parents=True)
    (exports / "first.csv").write_bytes((ROOT / "examples/basic/measurements.csv").read_bytes())

    def run(command: str) -> None:
        subprocess.run([str(python), "-m", "runledger", *shlex.split(command)[1:]], cwd=project, env=env,
                       capture_output=True, check=True, timeout=60)

    def check_run(status: str, command: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(command)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new CSV directory run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if [task["status"] for task in tasks] != [status, status]:
            raise RuntimeError("Unexpected CSV directory task states")

    run(expected[0])
    check_run("succeeded", expected[1])
    check_run("cached", expected[2])
    (exports / "second.csv").write_text("service,latency_ms\napi,5\n", encoding="utf-8")
    check_run("succeeded", expected[2])
    if "| api | 4 | 365 |" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("CSV directory report did not include the new export")


def check_inventory_template(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Follow the inventory guide using the installed template."""
    guide = "use-cases/python-inventory-csv.html"
    local = GuideBlocks()
    local.feed((ROOT / "website" / guide).read_text(encoding="utf-8"))
    expected = [
        "runledger init inventory-demo --template inventory --language en",
        "runledger run inventory-demo/workflow.json report --explain --language en",
        "runledger run inventory-demo/workflow.json report --explain --language en",
    ]
    if set(local.blocks) != {"inventory-template"} or local.blocks["inventory-template"].splitlines() != expected:
        raise ValueError("Inventory template guide commands changed")
    if published:
        from tools.check_starters import fetch
        live = GuideBlocks()
        live.feed(fetch(guide).decode("utf-8"))
        if live.blocks != local.blocks:
            raise ValueError("Published inventory template guide differs from the checkout")

    def run(command: str) -> None:
        subprocess.run([str(python), "-m", "runledger", *shlex.split(command)[1:]], cwd=root, env=env,
                       capture_output=True, check=True, timeout=60)

    run(expected[0])
    project = root / "inventory-demo"
    records = project / ".runledger/runs"

    def run_and_check(status: str) -> None:
        before = set(records.glob("*/record.json"))
        run(expected[1])
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new inventory template run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if [task["status"] for task in tasks] != [status, status]:
            raise RuntimeError("Unexpected inventory template task states")

    run_and_check("succeeded")
    run_and_check("cached")
    (project / "receipts/drafts/unapproved.csv").write_text("warehouse,sku,units\nNorth,NOTEBOOK,9999\n", encoding="utf-8")
    run_and_check("cached")
    (project / "receipts/new.csv").write_text("warehouse,sku,units\nNorth,NOTEBOOK,5\n", encoding="utf-8")
    run_and_check("succeeded")
    if "| North | NOTEBOOK | 14 |" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("Inventory template did not include the new receipt")


def check_script_starter(python: Path, root: Path, env: dict[str, str], *, name: str, published: bool) -> None:
    """Follow a checked script or module guide with the installed wheel."""
    from tools.build_website import STARTERS, build_starter
    from tools.check_starters import DownloadLinks, GUIDES, fetch, verify_archive

    block = {"existing-scripts": "existing-scripts-run", "module-report": "module-report-run"}[name]
    guide = "use-cases/" + GUIDES[name]
    source = (ROOT / "website" / guide).read_text(encoding="utf-8")
    local = GuideBlocks()
    local.feed(source)
    if set(local.blocks) != {block}:
        raise ValueError(f"{name} guide commands are missing")
    commands = local.blocks[block].splitlines()
    if len(commands) != 4 or any(not line.startswith("runledger ") for line in commands):
        raise ValueError(f"Invalid {name} guide commands")
    if published:
        live_source = fetch(guide).decode("utf-8")
        live_source = live_source.replace("\r\n", "\n").replace("\r", "\n")
        live = GuideBlocks()
        live.feed(live_source)
        if live.blocks != local.blocks:
            raise ValueError(f"Published {name} commands differ from the checked-in guide")
        links = DownloadLinks()
        links.feed(live_source)
        if f"../starters/{name}.zip" not in links.links:
            raise ValueError(f"Published {name} guide does not link to its starter")
        archive = fetch(f"starters/{name}.zip")
    else:
        archive_path = root / f"{name}.zip"
        build_starter(name, archive_path)
        archive = archive_path.read_bytes()
    verify_archive(name, archive)
    project = root / name
    project.mkdir()
    with ZipFile(BytesIO(archive)) as starter:
        for relative in STARTERS[name]:
            destination = project / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(starter.read(relative))

    def run(command: str) -> None:
        args = shlex.split(command)
        result = subprocess.run([str(python), "-m", "runledger", *args[1:]], cwd=project, env=env,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if result.returncode:
            raise RuntimeError(f"{name} command failed: {command}\n{result.stdout}\n{result.stderr}")

    def run_and_check(command: str, expected: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(command)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError(f"Expected one new {name} run")
        record = json.loads(added.pop().read_text(encoding="utf-8"))
        if [task["status"] for task in record["tasks"]] != [expected, expected]:
            raise RuntimeError(f"Unexpected {name} task statuses")

    for command in commands[:2]:
        run(command)
    run_and_check(commands[2], "succeeded")
    run_and_check(commands[3], "cached")
    report = project / "build/report.md"
    published_report = project / "build/published.md"
    original = report.read_text(encoding="utf-8")
    if published_report.read_text(encoding="utf-8") != original:
        raise RuntimeError("Published report differs from the original")
    with (project / "data/sales.csv").open("a", encoding="utf-8") as sales:
        sales.write("NewProduct,5\n")
    run_and_check(commands[3], "succeeded")
    changed = report.read_text(encoding="utf-8")
    if changed == original or "NewProduct" not in changed or published_report.read_text(encoding="utf-8") != changed:
        raise RuntimeError("Changing sales did not rebuild both reports")
    if name == "module-report":
        formatting = project / "src/sales_pipeline/formatting.py"
        source = formatting.read_text(encoding="utf-8")
        if "return value" not in source:
            raise RuntimeError("Module formatting example changed unexpectedly")
        formatting.write_text(source.replace("return value", 'return "Item " + value', 1), encoding="utf-8")
        run_and_check(commands[3], "succeeded")
        if "Item NewProduct" not in published_report.read_text(encoding="utf-8"):
            raise RuntimeError("Changing the imported module did not update the report")


def check_existing_scripts(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    check_script_starter(python, root, env, name="existing-scripts", published=published)


def check_ci_evidence(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Follow the CI guide with the installed wheel and inspect the generated workflow."""
    from tools.build_website import STARTERS, build_starter
    from tools.check_starters import DownloadLinks, EXTRA_GUIDES, fetch, verify_archive

    guide = "github-actions-workflow-evidence.html"
    source = (ROOT / "website/use-cases" / guide).read_text(encoding="utf-8")
    local = GuideBlocks()
    local.feed(source)
    if set(local.blocks) != {"ci-evidence-run"}:
        raise ValueError("CI evidence guide commands are missing")
    commands = local.blocks["ci-evidence-run"].splitlines()
    if len(commands) != 2 or any(not line.startswith("runledger ") for line in commands):
        raise ValueError("Invalid CI evidence guide commands")
    if published:
        live_source = fetch("use-cases/" + guide).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        live = GuideBlocks()
        live.feed(live_source)
        if live.blocks != local.blocks:
            raise ValueError("Published CI evidence commands differ from the checked-in guide")
        links = DownloadLinks()
        links.feed(live_source)
        if "../starters/basic.zip" not in links.links or EXTRA_GUIDES.get(guide) != "basic":
            raise ValueError("Published CI evidence guide does not link to its starter")
        archive = fetch("starters/basic.zip")
    else:
        path = root / "ci-starter.zip"
        build_starter("basic", path)
        archive = path.read_bytes()
    verify_archive("basic", archive)
    project = root / "ci-evidence"
    project.mkdir()
    with ZipFile(BytesIO(archive)) as starter:
        for relative in STARTERS["basic"]:
            destination = project / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(starter.read(relative))
    for command in commands:
        args = shlex.split(command)
        result = subprocess.run([str(python), "-m", "runledger", *args[1:]], cwd=project, env=env,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if result.returncode:
            raise RuntimeError(f"CI evidence guide command failed: {command}\n{result.stdout}\n{result.stderr}")
    workflow = (project / ".github/workflows/runledger.yml").read_text(encoding="utf-8")
    if not all(value in workflow for value in ("bundle-path:", "junit-path:", "actions/upload-artifact@v4")):
        raise RuntimeError("Generated CI workflow does not upload evidence")
    if not (project / "build/report.md").is_file():
        raise RuntimeError("CI evidence guide did not create its report")


def check_partitioned_starter(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Follow the measured example guide with the installed wheel."""
    from tools.build_website import STARTERS, build_starter
    from tools.check_starters import DownloadLinks, fetch, verify_archive

    guide = "partitioned-python-sales.html"
    source = (ROOT / "website/use-cases" / guide).read_text(encoding="utf-8")
    local = GuideBlocks()
    local.feed(source)
    if set(local.blocks) != {"partitioned-run"}:
        raise ValueError("Partitioned guide commands are missing")
    commands = local.blocks["partitioned-run"].splitlines()
    run = "runledger run workflow.json report --explain --language en"
    if commands != ["python generate.py --rows 1000", run, run, "python add_sale.py east", run]:
        raise ValueError("Unexpected partitioned guide commands")
    if published:
        live_source = fetch("use-cases/" + guide).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        live = GuideBlocks()
        live.feed(live_source)
        links = DownloadLinks()
        links.feed(live_source)
        if live.blocks != local.blocks or "../starters/partitioned-sales.zip" not in links.links:
            raise ValueError("Published partitioned guide differs from the checked-in guide")
        archive = fetch("starters/partitioned-sales.zip")
    else:
        path = root / "partitioned.zip"
        build_starter("partitioned-sales", path)
        archive = path.read_bytes()
    verify_archive("partitioned-sales", archive)
    project = root / "partitioned-sales"
    project.mkdir()
    with ZipFile(BytesIO(archive)) as starter:
        for relative in STARTERS["partitioned-sales"]:
            (project / relative).write_bytes(starter.read(relative))
    for index, command in enumerate(commands):
        args = shlex.split(command)
        invocation = [str(python), "-m", "runledger", *args[1:]] if args[0] == "runledger" else [str(python), *args[1:]]
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        result = subprocess.run(invocation, cwd=project, env={**env, "PYTHONIOENCODING": "utf-8"},
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if result.returncode:
            raise RuntimeError(f"Partitioned guide command failed: {command}\n{result.stdout}\n{result.stderr}")
        if args[0] == "runledger":
            added = set(records.glob("*/record.json")) - before
            if len(added) != 1:
                raise RuntimeError("Expected one partitioned workflow record")
            record = json.loads(added.pop().read_text(encoding="utf-8"))
            statuses = {task["name"]: task["status"] for task in record["tasks"]}
            expected = ({"east": "succeeded", "west": "succeeded", "report": "succeeded"} if index == 1 else
                        {"east": "cached", "west": "cached", "report": "cached"} if index == 2 else
                        {"east": "succeeded", "west": "cached", "report": "succeeded"})
            if statuses != expected:
                raise RuntimeError(f"Unexpected partitioned workflow states: {statuses}")
    if "Pen" not in (project / "build/report.md").read_text(encoding="utf-8"):
        raise RuntimeError("Partitioned report was not updated")


def check(wheel: Path | None = None) -> None:
    verified_digest = None
    if wheel is not None:
        wheel = wheel.resolve(strict=True)
        if wheel.suffix != ".whl" or not wheel.name.startswith("runledger-"):
            raise ValueError("Expected a Runledger wheel")
        blocks, wheel_url, version = guide_blocks(), WHEEL_URL, None
    else:
        blocks, wheel_url, version = published_guide()
        verified_digest = verify_published_wheel(wheel_url)
        from tools.check_starters import fetch
        validate_home_metadata(fetch("").decode("utf-8"), version)
    platform = "windows" if os.name == "nt" else "posix"
    with tempfile.TemporaryDirectory(prefix="runledger-first-run-") as temporary:
        root = Path(temporary)
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(key, None)
        env.pop("PIP_NO_INDEX", None)
        env.update(PIP_DISABLE_PIP_VERSION_CHECK="1", RUNLEDGER_TEST_PYTHON=sys.executable)
        if wheel is not None:
            env["PIP_NO_INDEX"] = "1"
        else:
            env["PIP_NO_CACHE_DIR"] = "1"
        for step in ("install", "run"):
            command = blocks[f"{platform}-{step}"]
            if wheel is not None:
                command = command.replace(wheel_url, wheel.as_uri())
            elif step == "install":
                # Pin the download that pip actually installs to the verified digest.
                command = command.replace(wheel_url, f"'{wheel_url}#sha256={verified_digest}'")
            # Select the interpreter running this check, as instructed for systems
            # whose default python3 or py launcher is older than 3.11.
            if platform == "windows":
                executable = sys.executable.replace("'", "''")
                command = command.replace("py -3", f"& '{executable}'")
                shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'\n" + command]
            else:
                command = command.replace("python3", '"$RUNLEDGER_TEST_PYTHON"')
                shell = ["sh", "-eu", "-c", command]
            result = subprocess.run(shell, cwd=root, env=env, capture_output=True, text=True, timeout=180)
            if result.returncode:
                raise RuntimeError(f"Guide {step} failed:\n{result.stdout}\n{result.stderr}")
        project = root / "my-project"
        records = [json.loads(path.read_text(encoding="utf-8")) for path in (project / ".runledger/runs").glob("*/record.json")]
        statuses = sorted(sorted(task["status"] for task in record["tasks"]) for record in records)
        if statuses != [["cached", "cached"], ["succeeded", "succeeded"]]:
            raise RuntimeError(f"Unexpected first-run history: {statuses}")
        report = project / "build/report.md"
        before = report.read_text(encoding="utf-8")
        sales = project / "sales.csv"
        sales.write_text(sales.read_text(encoding="utf-8").replace("Notebook,12", "Notebook,99"), encoding="utf-8")
        python = root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
        if version:
            installed = subprocess.check_output([str(python), "-m", "runledger", "--version"], cwd=root, env=env,
                                                text=True, timeout=30).strip()
            if installed != version:
                raise RuntimeError(f"Published guide requested {version}, installed {installed}")
        subprocess.run([str(python), "-m", "runledger", "run", "my-project/workflow.json", "report"],
                       cwd=root, env=env, capture_output=True, check=True, timeout=60)
        if report.read_text(encoding="utf-8") == before:
            raise RuntimeError("Changing the sales data did not rebuild the report")
        check_dashboard(python, project, root, env)
        check_csv_scaffold(python, root, env, published=wheel is None)
        check_csv_directory(python, root, env)
        check_csv_exports_starter(python, root, env, published=wheel is None)
        check_csv_globs(python, root, env)
        check_inventory_template(python, root, env, published=wheel is None)
        check_existing_scripts(python, root, env, published=wheel is None)
        check_script_starter(python, root, env, name="module-report", published=wheel is None)
        check_ci_evidence(python, root, env, published=wheel is None)
        check_partitioned_starter(python, root, env, published=wheel is None)
        if wheel is None:
            from tools.check_published_builder import check_builder
            check_builder(python, root, env, published=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wheel", type=Path)
    source.add_argument("--wheel-dir", type=Path)
    source.add_argument("--published", action="store_true", help="Test the live guide and its public release wheel")
    args = parser.parse_args()
    if args.published:
        check()
        print("Published first-run guide verified")
        return
    wheels = [args.wheel] if args.wheel else list(args.wheel_dir.glob("runledger-*.whl"))
    if len(wheels) != 1:
        parser.error("Expected exactly one Runledger wheel")
    check(wheels[0])
    print("First-run guide verified")


if __name__ == "__main__":
    main()
