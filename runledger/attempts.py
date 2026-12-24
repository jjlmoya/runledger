"""Select safe attempt metadata for human-facing views of recorded runs."""

import math
from typing import Any


def display_attempts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    attempts = []
    for item in value[:11]:
        if not isinstance(item, dict):
            continue
        number, status = item.get("number"), item.get("status")
        code, elapsed = item.get("returncode"), item.get("elapsed_seconds")
        if type(number) is not int or not 1 <= number <= 11 or status not in ("succeeded", "failed", "timeout", "interrupted"):
            continue
        if type(code) is not int or not -(2 ** 31) <= code < 2 ** 32:
            code = None
        if (type(elapsed) not in (int, float) or not 0 <= elapsed <= 10 ** 12
                or (type(elapsed) is float and not math.isfinite(elapsed))):
            elapsed = None
        attempts.append({"number": number, "status": status, "returncode": code, "elapsed_seconds": elapsed})
    return attempts
