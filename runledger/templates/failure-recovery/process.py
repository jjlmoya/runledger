"""Collect, validate and publish a small sales report."""

import csv
import json
from pathlib import Path
import sys

BUILD = Path("build")


def collect():
    with Path("sales.csv").open(encoding="utf-8", newline="") as source:
        rows = [{"sku": row["sku"], "units": int(row["units"])} for row in csv.DictReader(source)]
    BUILD.mkdir(exist_ok=True)
    (BUILD / "units.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def validate():
    rows = json.loads((BUILD / "units.json").read_text(encoding="utf-8"))
    limit = json.loads(Path("rules.json").read_text(encoding="utf-8"))["maximum_units"]
    total = sum(row["units"] for row in rows)
    if total > limit:
        sys.exit(f"Validation failed: {total} units exceeds the limit of {limit}. Check rules.json.")
    (BUILD / "validated.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def publish():
    rows = json.loads((BUILD / "validated.json").read_text(encoding="utf-8"))
    lines = ["# Sales report", "", "| SKU | Units |", "| --- | ---: |"]
    lines.extend(f"| {row['sku']} | {row['units']} |" for row in rows)
    (BUILD / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    {"collect": collect, "validate": validate, "publish": publish}[sys.argv[1]]()
