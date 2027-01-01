"""Aggregate one region's sales by product."""

import csv
import json
from pathlib import Path
import sys


if __name__ == "__main__":
    region = sys.argv[1]
    if region not in ("east", "west"):
        raise SystemExit("Region must be east or west")
    totals = {}
    with Path(f"data/{region}.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            product, units, price = row["product"], int(row["units"]), int(row["unit_cents"])
            if not product or units < 0 or price < 0:
                raise ValueError("Invalid sale")
            entry = totals.setdefault(product, {"units": 0, "cents": 0})
            entry["units"] += units
            entry["cents"] += units * price
    Path("build").mkdir(exist_ok=True)
    Path(f"build/{region}.json").write_text(json.dumps(totals, sort_keys=True, indent=2) + "\n", encoding="utf-8")
