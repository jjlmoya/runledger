"""Create a Markdown sales report from a CSV."""

import csv
from collections import Counter
from pathlib import Path

from .formatting import table_label


def main() -> None:
    totals: Counter[str] = Counter()
    with Path("data/sales.csv").open(encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(stream)
        if not rows.fieldnames or not {"product", "units"}.issubset(rows.fieldnames):
            raise ValueError("sales.csv requires product and units columns")
        for row in rows:
            product, units = (row["product"] or "").strip(), int(row["units"] or "")
            if not product or units < 0:
                raise ValueError("Products must be nonempty and units nonnegative")
            totals[product] += units
    lines = ["# Sales report", "", "| Product | Units |", "| --- | ---: |"]
    lines.extend(f"| {table_label(product)} | {units} |" for product, units in sorted(totals.items()))
    lines.append(f"| **Total** | **{sum(totals.values())}** |")
    Path("build").mkdir(exist_ok=True)
    Path("build/report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
