"""Inspect a sample of a CSV without exposing row values or changing files."""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .csv_report import DELIMITERS, delimiter_character, supported_number


def resolve_delimiters(paths: list[Path], delimiter: str) -> str:
    """Resolve an optional separator from bounded samples of every input file."""
    if delimiter != "auto":
        delimiter_character(delimiter)
        return delimiter
    selected = None
    for path in paths:
        candidates = []
        for name, separator in DELIMITERS.items():
            try:
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.reader(stream, delimiter=separator, strict=True)
                    header = next(reader, [])
                    if len(header) < 2 or any(not cell for cell in header) or len(set(header)) != len(header):
                        continue
                    valid = True
                    sampled = 0
                    for row in reader:
                        if not row:
                            continue
                        if len(row) != len(header):
                            valid = False
                            break
                        sampled += 1
                        if sampled == 100:
                            break
                    if valid:
                        candidates.append(name)
            except csv.Error:
                continue
        if len(candidates) != 1:
            raise ValueError(f"Cannot determine a unique CSV separator for {path.name}. Specify --delimiter explicitly.")
        if selected is not None and selected != candidates[0]:
            raise ValueError("CSV files use different separators. Use a consistent separator for the report.")
        selected = candidates[0]
    if selected is None:
        raise ValueError("No CSV files to inspect.")
    return selected


def is_report_number(value: str) -> bool:
    """Match the finite decimal range accepted by the CSV report."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return supported_number(number)


def inspect_csv(path: str | Path, *, rows: int = 100, delimiter: str = "comma") -> dict:
    if type(rows) is not int or not 1 <= rows <= 10000:
        raise ValueError("Sample size must be between 1 and 10000 rows.")
    delimiter = resolve_delimiters([Path(path)], delimiter)
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter_character(delimiter), strict=True)
        headers = next(reader, [])
        if not headers or any(not name for name in headers) or len(set(headers)) != len(headers):
            raise ValueError("CSV must have nonempty, unique column names.")
        columns = [{"name": name, "empty": 0, "numeric": 0, "text": 0} for name in headers]
        sampled = 0
        for record in reader:
            if not record:
                continue
            if sampled == rows:
                break
            if len(record) != len(headers):
                raise ValueError(f"CSV record ending on line {reader.line_num} has the wrong number of fields.")
            sampled += 1
            for column, value in zip(columns, record):
                if not value.strip():
                    column["empty"] += 1
                elif is_report_number(value):
                    column["numeric"] += 1
                else:
                    column["text"] += 1
        else:
            return result(columns, sampled, False, delimiter)
    return result(columns, sampled, True, delimiter)


def result(columns: list[dict], sampled: int, truncated: bool, delimiter: str) -> dict:
    for column in columns:
        numeric, text = column["numeric"], column["text"]
        column["observed_type"] = ("mixed" if numeric and text else "numeric" if numeric
                                   else "text" if text else "empty")
    alternatives = [name for name, char in DELIMITERS.items()
                    if name != delimiter and len(columns) == 1 and char in columns[0]["name"]]
    return {"delimiter": delimiter, "sampled_rows": sampled, "truncated": truncated,
            "columns": columns, "possible_delimiters": alternatives}
