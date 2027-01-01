"""Append one sample sale to a generated regional CSV."""

import argparse
import csv
from pathlib import Path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("region", choices=("east", "west"))
    args = parser.parse_args()
    path = Path(__file__).resolve().parent / "data" / f"{args.region}.csv"
    if not path.is_file() or path.is_symlink():
        parser.error("Generate the regional CSVs first.")
    with path.open("a", newline="", encoding="utf-8") as stream:
        csv.writer(stream, lineterminator="\n").writerow(("Pen", 3, 1250))
    print(f"Added a sale to {args.region}.")
