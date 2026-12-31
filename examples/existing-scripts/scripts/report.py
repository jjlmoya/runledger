"""Build a sales report from a CSV file."""

import csv
from collections import Counter
from pathlib import Path


def main() -> None:
    totals: Counter[str] = Counter()
    with Path("data/sales.csv").open(encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source)
        if not rows.fieldnames or not {"product", "units"}.issubset(rows.fieldnames):
            raise ValueError("sales.csv requires product and units columns")
        for row in rows:
            product = (row["product"] or "").strip()
            units = int(row["units"] or "")
            if not product or units < 0:
                raise ValueError("Products must be nonempty and units nonnegative")
            totals[product] += units
    lines = ["# Sales report", "", "| Product | Units |", "| --- | ---: |"]
    for product, units in sorted(totals.items()):
        label = product.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")
        lines.append(f"| {label} | {units} |")
    lines.append(f"| **Total** | **{sum(totals.values())}** |")
    Path("build").mkdir(exist_ok=True)
    Path("build/report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
