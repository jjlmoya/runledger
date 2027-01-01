"""Prepare a local copy of the report for publication."""

from pathlib import Path


if __name__ == "__main__":
    report = Path("build/report.md").read_text(encoding="utf-8")
    Path("build/published.md").write_text(report, encoding="utf-8")
