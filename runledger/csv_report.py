"""Summarize a CSV by a column and render the result as Markdown.

This module also runs as a standalone script in generated projects.
"""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import sys


DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}


def delimiter_character(name: str) -> str:
    if name not in DELIMITERS:
        raise ValueError("Delimiter must be comma, semicolon, tab or pipe.")
    return DELIMITERS[name]


def read_columns(path: Path, delimiter: str = "comma") -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        columns = next(csv.reader(stream, delimiter=delimiter_character(delimiter), strict=True), [])
    if not columns or any(not column for column in columns) or len(set(columns)) != len(columns):
        raise ValueError("CSV must have nonempty, unique column names.")
    return columns


def supported_number(value: Decimal) -> bool:
    return (value.is_finite() and abs(value.adjusted()) <= 100
            and abs(value.as_tuple().exponent) <= 100 and len(value.as_tuple().digits) <= 100)


def csv_files(directory: Path, root: Path) -> list[Path]:
    """List direct CSV children in the same case-sensitive order as input globs."""
    paths = []
    root = root.resolve()
    outputs = {(root / name).resolve() for name in ("build/summary.json", "build/report.md")}
    for path in sorted(directory.iterdir(), key=lambda item: item.name):
        if not path.name.endswith(".csv"):
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"CSV path leaves the project: {path.name}")
        if resolved in outputs:
            raise ValueError(f"CSV path points to a generated output: {path.name}")
        if path.is_file():
            paths.append(path)
    if not paths:
        raise ValueError("The CSV directory has no matching files.")
    return paths


def glob_csv_files(patterns: list[str], excludes: list[str], root: Path) -> list[Path]:
    """Find CSV files with the same pattern rules used by the workflow."""
    if __package__:
        from .path_patterns import matching_names, unmatched_patterns
    else:
        from runledger_patterns import matching_names, unmatched_patterns

    if (not isinstance(patterns, list) or not patterns or not isinstance(excludes, list)
            or not all(isinstance(p, str) for p in [*patterns, *excludes])
            or not all(p.endswith(".csv") for p in patterns)):
        raise ValueError("Provide CSV patterns and exclusion patterns as lists of strings.")
    root = root.resolve()
    paths = []
    for name in matching_names(root, patterns, excludes):
        path = root / name
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or any(
                part.casefold() in (".git", ".runledger") for part in resolved.relative_to(root).parts):
            raise ValueError(f"CSV path leaves the project or points to a reserved directory: {name}")
        if resolved in {(root / "build/summary.json").resolve(), (root / "build/report.md").resolve()}:
            raise ValueError(f"CSV path points to a generated output: {name}")
        if path.is_file():
            paths.append(path)
    if unmatched_patterns(tuple(patterns), tuple(path.relative_to(root).as_posix() for path in paths)):
        raise ValueError("Every CSV pattern must match at least one file after exclusions.")
    return sorted(paths, key=lambda path: path.relative_to(root).as_posix())


def summarize_data(paths: list[Path], group: str, sum_column: str | None = None, *, delimiter: str = "comma") -> dict:
    """Compute the same summary used by generated reports without writing files."""
    totals: dict[str, dict] = {}
    for path in paths:
        columns = read_columns(path, delimiter)
        if group not in columns or (sum_column is not None and sum_column not in columns):
            raise ValueError(f"The selected columns must exist in {path.name}.")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for line, row in enumerate(csv.DictReader(stream, delimiter=delimiter_character(delimiter), strict=True), 2):
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"{path.name} record {line} has the wrong number of fields.")
                key = row[group]
                entry = totals.setdefault(key, {"count": 0, "sum": Decimal(0)})
                entry["count"] += 1
                if sum_column is not None:
                    try:
                        value = Decimal(row[sum_column])
                    except InvalidOperation as exc:
                        raise ValueError(f"{path.name} record {line} has an invalid number.") from exc
                    if not supported_number(value):
                        raise ValueError(f"{path.name} record {line} has an unsupported number.")
                    with localcontext() as context:
                        context.prec = 512
                        entry["sum"] += value
    return {"group": group, "sum_column": sum_column, "rows": [
        {"group": key, "count": entry["count"],
         **({"sum": format(entry["sum"], "f")} if sum_column is not None else {})}
        for key, entry in sorted(totals.items())
    ]}


def summarize(paths: list[Path], group: str, sum_column: str | None = None, *, delimiter: str = "comma") -> None:
    result = summarize_data(paths, group, sum_column, delimiter=delimiter)
    Path("build").mkdir(exist_ok=True)
    Path("build/summary.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8", newline="\n")


def markdown_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_report(summary: dict) -> str:
    summed = summary["sum_column"]
    headings = [markdown_cell(summary["group"]), "Rows"]
    if summed is not None:
        headings.append("Sum of " + markdown_cell(summed))
    lines = ["# CSV report", "", "| " + " | ".join(headings) + " |",
             "| " + " | ".join(["---", "---:"] + (["---:"] if summed is not None else [])) + " |"]
    for row in summary["rows"]:
        cells = [markdown_cell(row["group"]), str(row["count"])]
        if summed is not None:
            cells.append(row["sum"])
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def report() -> None:
    summary = json.loads(Path("build/summary.json").read_text(encoding="utf-8"))
    Path("build/report.md").write_text(render_report(summary), encoding="utf-8", newline="\n")


def main(args: list[str]) -> None:
    try:
        delimiter = "comma"
        if args[:1] == ["--delimiter"]:
            if len(args) < 3:
                raise ValueError("Provide a delimiter name and a command.")
            delimiter = args[1]
            delimiter_character(delimiter)
            args = args[2:]
        if len(args) in (3, 4) and args[0] == "summarize":
            summarize([Path(args[1])], args[2], args[3] if len(args) == 4 else None, delimiter=delimiter)
        elif len(args) in (3, 4) and args[0] == "summarize-directory":
            summarize(csv_files(Path(args[1]), Path.cwd()), args[2], args[3] if len(args) == 4 else None,
                      delimiter=delimiter)
        elif len(args) in (4, 5) and args[0] == "summarize-globs":
            summarize(glob_csv_files(json.loads(args[1]), json.loads(args[2]), Path.cwd()),
                      args[3], args[4] if len(args) == 5 else None, delimiter=delimiter)
        elif args == ["report"]:
            report()
        else:
            raise ValueError("Use summarize CSV GROUP [SUM] or report.")
    except (OSError, ValueError, csv.Error, UnicodeError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
