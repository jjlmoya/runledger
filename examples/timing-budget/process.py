"""A small sales workflow with a configurable simulated aggregation delay."""

import csv
import json
from pathlib import Path
import sys
import time

BUILD = Path("build")


def summarize():
    delay = json.loads(Path("workload.json").read_text(encoding="utf-8"))["aggregate_delay_seconds"]
    time.sleep(delay)
    totals = {}
    with Path("sales.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            totals[row["product"]] = totals.get(row["product"], 0) + int(row["units"])
    BUILD.mkdir(exist_ok=True)
    (BUILD / "summary.json").write_text(json.dumps(totals, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def report():
    totals = json.loads((BUILD / "summary.json").read_text(encoding="utf-8"))
    lines = ["# Sales report", "", "| Product | Units |", "| --- | ---: |"]
    lines.extend(f"| {product} | {units} |" for product, units in sorted(totals.items()))
    (BUILD / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    {"summarize": summarize, "report": report}[sys.argv[1]]()
