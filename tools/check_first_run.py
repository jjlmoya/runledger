"""Exercise the published first-run guide against a locally built wheel."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
WHEEL_URL = "https://github.com/jjlmoya/runledger/releases/download/v{{VERSION}}/runledger-{{VERSION}}-py3-none-any.whl"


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


def guide_blocks() -> dict[str, str]:
    parser = GuideBlocks()
    parser.feed((ROOT / "website/get-started.html").read_text(encoding="utf-8"))
    expected = {"posix-install", "posix-run", "windows-install", "windows-run"}
    if set(parser.blocks) != expected or any(not block.strip() for block in parser.blocks.values()):
        raise ValueError("First-run guide blocks are missing")
    for platform in ("posix", "windows"):
        if parser.blocks[f"{platform}-install"].count(WHEEL_URL) != 1:
            raise ValueError("Install block must contain the release wheel URL once")
    return parser.blocks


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


def check(wheel: Path) -> None:
    wheel = wheel.resolve(strict=True)
    if wheel.suffix != ".whl" or not wheel.name.startswith("runledger-"):
        raise ValueError("Expected a Runledger wheel")
    blocks = guide_blocks()
    platform = "windows" if os.name == "nt" else "posix"
    with tempfile.TemporaryDirectory(prefix="runledger-first-run-") as temporary:
        root = Path(temporary)
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(key, None)
        env.update(PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
                   RUNLEDGER_TEST_PYTHON=sys.executable)
        for step in ("install", "run"):
            command = blocks[f"{platform}-{step}"].replace(WHEEL_URL, wheel.as_uri())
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
        subprocess.run([str(python), "-m", "runledger", "run", "my-project/workflow.json", "report"],
                       cwd=root, env=env, capture_output=True, check=True, timeout=60)
        if report.read_text(encoding="utf-8") == before:
            raise RuntimeError("Changing the sales data did not rebuild the report")
        check_dashboard(python, project, root, env)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wheel", type=Path)
    source.add_argument("--wheel-dir", type=Path)
    args = parser.parse_args()
    wheels = [args.wheel] if args.wheel else list(args.wheel_dir.glob("runledger-*.whl"))
    if len(wheels) != 1:
        parser.error("Expected exactly one Runledger wheel")
    check(wheels[0])
    print("First-run guide verified")


if __name__ == "__main__":
    main()
