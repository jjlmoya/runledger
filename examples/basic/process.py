"""Transform a small set of measurements into a reproducible report."""

import csv
import json
import statistics
import sys
from pathlib import Path

BUILD = Path("build")
SUMMARY = BUILD / "summary.json"


def summarize():
    groups = {}
    with Path("measurements.csv").open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            groups.setdefault(row["service"], []).append(float(row["latency_ms"]))
    summary = {
        service: {"count": len(values), "mean_ms": statistics.mean(values)}
        for service, values in sorted(groups.items())
    }
    BUILD.mkdir(exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def report():
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    lines = ["# Latency report", "", "| Service | Samples | Mean (ms) |", "| --- | ---: | ---: |"]
    for service, values in sorted(summary.items()):
        lines.append(f"| {service} | {values['count']} | {values['mean_ms']:.2f} |")
    (BUILD / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    {"summarize": summarize, "report": report}[sys.argv[1]]()
