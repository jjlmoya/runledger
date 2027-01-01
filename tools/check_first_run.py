"""Exercise the first-run guide with a local wheel or the public website."""

from __future__ import annotations

import argparse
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


def check_existing_scripts(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    """Follow the checked guide with the installed wheel and verified starter."""
    from tools.build_website import STARTERS, build_starter
    from tools.check_starters import DownloadLinks, fetch, verify_archive

    source = (ROOT / "website/use-cases/run-existing-python-scripts.html").read_text(encoding="utf-8")
    local = GuideBlocks()
    local.feed(source)
    if set(local.blocks) != {"existing-scripts-run"}:
        raise ValueError("Existing scripts guide commands are missing")
    commands = local.blocks["existing-scripts-run"].splitlines()
    if len(commands) != 4 or any(not line.startswith("runledger ") for line in commands):
        raise ValueError("Invalid existing scripts guide commands")
    if published:
        live_source = fetch("use-cases/run-existing-python-scripts.html").decode("utf-8")
        live_source = live_source.replace("\r\n", "\n").replace("\r", "\n")
        live = GuideBlocks()
        live.feed(live_source)
        if live.blocks != local.blocks:
            raise ValueError("Published existing scripts commands differ from the checked-in guide")
        links = DownloadLinks()
        links.feed(live_source)
        if "../starters/existing-scripts.zip" not in links.links:
            raise ValueError("Published existing scripts guide does not link to its starter")
        archive = fetch("starters/existing-scripts.zip")
    else:
        archive_path = root / "existing-scripts.zip"
        build_starter("existing-scripts", archive_path)
        archive = archive_path.read_bytes()
    verify_archive("existing-scripts", archive)
    project = root / "existing-scripts"
    project.mkdir()
    with ZipFile(BytesIO(archive)) as starter:
        for name in STARTERS["existing-scripts"]:
            destination = project / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(starter.read(name))

    def run(command: str) -> None:
        args = shlex.split(command)
        result = subprocess.run([str(python), "-m", "runledger", *args[1:]], cwd=project, env=env,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if result.returncode:
            raise RuntimeError(f"Existing scripts command failed: {command}\n{result.stdout}\n{result.stderr}")

    def run_and_check(command: str, expected: str) -> None:
        records = project / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        run(command)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new existing scripts run")
        record = json.loads(added.pop().read_text(encoding="utf-8"))
        if [task["status"] for task in record["tasks"]] != [expected, expected]:
            raise RuntimeError("Unexpected existing scripts task statuses")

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


def check(wheel: Path | None = None) -> None:
    if wheel is not None:
        wheel = wheel.resolve(strict=True)
        if wheel.suffix != ".whl" or not wheel.name.startswith("runledger-"):
            raise ValueError("Expected a Runledger wheel")
        blocks, wheel_url, version = guide_blocks(), WHEEL_URL, None
    else:
        blocks, wheel_url, version = published_guide()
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
        check_existing_scripts(python, root, env, published=wheel is None)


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
