"""Reconcile receipt batches into a stock summary and Markdown report."""

import csv
import json
from collections import Counter
from pathlib import Path
import sys


def reconcile():
    stock = Counter()
    for path in sorted(Path("receipts").rglob("*.csv")):
        parts = path.relative_to("receipts").parts
        if path.suffix != ".csv" or parts[0] == "drafts" or any(p.casefold() in (".git", ".runledger") for p in parts):
            continue
        with path.open(encoding="utf-8", newline="") as source:
            rows = csv.DictReader(source)
            if not rows.fieldnames or not {"warehouse", "sku", "units"}.issubset(rows.fieldnames):
                raise ValueError(f"{path} requires warehouse, sku and units columns")
            for row in rows:
                warehouse, sku = (row["warehouse"] or "").strip(), (row["sku"] or "").strip()
                if not warehouse or not sku:
                    raise ValueError(f"{path} has an empty warehouse or SKU")
                stock[(warehouse, sku)] += int(row["units"] or "")
    result = [{"warehouse": warehouse, "sku": sku, "units": units}
              for (warehouse, sku), units in sorted(stock.items())]
    Path("build").mkdir(exist_ok=True)
    Path("build/stock.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")


def report():
    stock = json.loads(Path("build/stock.json").read_text(encoding="utf-8"))
    lines = ["# Inventory report", "", "| Warehouse | SKU | Units |", "| --- | --- | ---: |"]
    for row in stock:
        warehouse, sku = (str(row[key]).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
                          for key in ("warehouse", "sku"))
        lines.append(f"| {warehouse} | {sku} | {row['units']} |")
    Path("build/report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    {"reconcile": reconcile, "report": report}[sys.argv[1]]()
