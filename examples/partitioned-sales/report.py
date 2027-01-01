"""Combine regional aggregates into a sales report."""

import json
from pathlib import Path


totals = {}
for region in ("east", "west"):
    values = json.loads(Path(f"build/{region}.json").read_text(encoding="utf-8"))
    for product, sale in values.items():
        entry = totals.setdefault(product, {"units": 0, "cents": 0})
        entry["units"] += sale["units"]
        entry["cents"] += sale["cents"]
lines = ["# Regional sales", "", "| Product | Units | Revenue |", "| --- | ---: | ---: |"]
for product, sale in sorted(totals.items()):
    lines.append(f"| {product} | {sale['units']} | {sale['cents'] // 100}.{sale['cents'] % 100:02d} |")
Path("build/report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
