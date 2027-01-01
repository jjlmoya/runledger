"""Inspect a sample of a CSV without exposing row values or changing files."""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .csv_report import supported_number


def is_report_number(value: str) -> bool:
    """Match the finite decimal range accepted by the CSV report."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return supported_number(number)


def inspect_csv(path: str | Path, *, rows: int = 100) -> dict:
    if type(rows) is not int or not 1 <= rows <= 10000:
        raise ValueError("Sample size must be between 1 and 10000 rows.")
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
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
            return result(columns, sampled, False)
    return result(columns, sampled, True)


def result(columns: list[dict], sampled: int, truncated: bool) -> dict:
    for column in columns:
        numeric, text = column["numeric"], column["text"]
        column["observed_type"] = ("mixed" if numeric and text else "numeric" if numeric
                                   else "text" if text else "empty")
    return {"sampled_rows": sampled, "truncated": truncated, "columns": columns}
