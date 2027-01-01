"""Generate deterministic regional sales CSVs without overwriting existing files."""

import argparse
import csv
from pathlib import Path


REGIONS = ("east", "west")
PRODUCTS = ("Notebook", "Pencil", "Folder", "Pen", "Marker", "Eraser")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000, help="Rows per region")
    args = parser.parse_args()
    if not 1 <= args.rows <= 1_000_000:
        parser.error("--rows must be between 1 and 1000000")
    directory = Path(__file__).resolve().parent / "data"
    paths = [directory / f"{region}.csv" for region in REGIONS]
    if any(path.exists() or path.is_symlink() for path in paths):
        parser.error("Sales CSVs already exist. Move or remove them before generating new data.")
    directory.mkdir(exist_ok=True)
    for index, path in enumerate(paths):
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("product", "units", "unit_cents"))
            for row in range(args.rows):
                product = PRODUCTS[(row + index) % len(PRODUCTS)]
                writer.writerow((product, 1 + row % 5, 125 + (row * 17 + index * 29) % 5000))
    print(f"Created {args.rows} sales rows per region in data/.")


if __name__ == "__main__":
    main()
