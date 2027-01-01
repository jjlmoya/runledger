"""Verify that published use case guides link to the tested starter files."""

from __future__ import annotations

from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile

from .build_website import STARTERS, build_starter


SITE = "https://jjlmoya.github.io/runledger/"
GUIDES = {
    "basic": "python-csv-report-automation.html",
    "inventory": "python-inventory-csv.html",
    "csv-exports": "python-csv-directory-reports.html",
    "failure-recovery": "python-workflow-failure-recovery.html",
    "existing-scripts": "run-existing-python-scripts.html",
    "module-report": "run-python-package-modules.html",
    "partitioned-sales": "partitioned-python-sales.html",
}
EXTRA_GUIDES = {"github-actions-workflow-evidence.html": "basic"}
MAX_BYTES = 2_000_000


class DownloadLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: set[str] = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a" and "download" in attributes and attributes.get("href"):
            self.links.add(attributes["href"])


def verify_archive(name: str, data: bytes) -> None:
    """Compare archive contents with trusted sources before any extraction."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"Starter archive is too large: {name}")
    with tempfile.TemporaryDirectory() as temporary:
        expected = Path(temporary) / "expected.zip"
        build_starter(name, expected)
        with ZipFile(expected) as reference, ZipFile(BytesIO(data)) as published:
            names = reference.namelist()
            if sorted(published.namelist()) != sorted(names):
                raise ValueError(f"Starter file list differs: {name}")
            for entry in names:
                if (published.getinfo(entry).file_size != reference.getinfo(entry).file_size
                        or published.read(entry) != reference.read(entry)):
                    raise ValueError(f"Starter content differs: {name}/{entry}")


def fetch(path: str) -> bytes:
    result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                             "--proto-redir", "=https", "--max-time", "30", "--max-filesize", str(MAX_BYTES), SITE + path],
                            capture_output=True, check=True, timeout=40)
    if len(result.stdout) > MAX_BYTES:
        raise ValueError("Published file exceeds the size limit")
    return result.stdout


def main() -> None:
    if set(GUIDES) != set(STARTERS):
        raise ValueError("Every starter must have a guide")
    for name, guide in [*GUIDES.items(), *((name, guide) for guide, name in EXTRA_GUIDES.items())]:
        links = DownloadLinks()
        links.feed(fetch("use-cases/" + guide).decode("utf-8"))
        if "../starters/" + name + ".zip" not in links.links:
            raise ValueError(f"Published guide does not link to its starter: {guide}")
        verify_archive(name, fetch("starters/" + name + ".zip"))
        print(f"Verified published starter: {name}")


if __name__ == "__main__":
    main()
