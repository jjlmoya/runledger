"""Inspect GitHub's rolling repository traffic windows locally."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from .distribution_report import REPOSITORY, github_json

KINDS = ("views", "clones")


def count(value: object) -> bool:
    return type(value) is int and value >= 0


def timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Invalid traffic timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Traffic timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def validate(snapshot: object) -> datetime:
    if not isinstance(snapshot, dict) or snapshot.get("repository") != REPOSITORY:
        raise ValueError("Snapshot must describe the Runledger repository")
    observed = timestamp(snapshot.get("observed_at"))
    for kind in KINDS:
        window = snapshot.get(kind)
        if (not isinstance(window, dict) or not count(window.get("count"))
                or not count(window.get("uniques")) or window["uniques"] > window["count"]
                or not isinstance(window.get(kind), list)):
            raise ValueError(f"Invalid {kind} window")
        seen = set()
        for day in window[kind]:
            if (not isinstance(day, dict) or not count(day.get("count"))
                    or not count(day.get("uniques")) or day["uniques"] > day["count"]):
                raise ValueError(f"Invalid daily {kind} counters")
            date = timestamp(day.get("timestamp")).date()
            if date in seen:
                raise ValueError(f"Duplicate daily {kind} timestamp")
            seen.add(date)
    for key, label in (("referrers", "referrer"), ("paths", "path")):
        entries = snapshot.get(key)
        if not isinstance(entries, list):
            raise ValueError(f"Invalid {key}")
        for entry in entries:
            if (not isinstance(entry, dict) or not isinstance(entry.get(label), str)
                    or not count(entry.get("count")) or not count(entry.get("uniques"))
                    or entry["uniques"] > entry["count"]):
                raise ValueError(f"Invalid {key} entry")
    return observed


def collect() -> dict:
    base = f"repos/{REPOSITORY}/traffic"
    snapshot = {"repository": REPOSITORY, "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    def fetch(endpoint: str) -> object:
        try:
            return github_json(endpoint)
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"GitHub could not read {endpoint}. Traffic requires repository push access.") from exc

    for kind in KINDS:
        snapshot[kind] = fetch(f"{base}/{kind}")
    for key in ("referrers", "paths"):
        snapshot[key] = fetch(f"{base}/popular/{key}")
    validate(snapshot)
    return snapshot


def compare(before: dict, after: dict) -> dict:
    if validate(before) > validate(after):
        raise ValueError("Baseline must not be newer than the current observation")
    result = {}
    for kind in KINDS:
        old = {timestamp(d["timestamp"]).date(): d for d in before[kind][kind]}
        new = {timestamp(d["timestamp"]).date(): d for d in after[kind][kind]}
        changes = []
        for date in sorted(old.keys() | new.keys()):
            previous, current = old.get(date), new.get(date)
            values = lambda day: None if day is None else (day["count"], day["uniques"])
            if values(previous) != values(current):
                changes.append({"date": date.isoformat(), "before": values(previous), "after": values(current)})
        result[kind] = changes
    return result


def markdown(snapshot: dict, baseline: dict | None = None) -> str:
    validate(snapshot)
    lines = [f"# Local GitHub traffic · {snapshot['observed_at']}", "",
             "GitHub rolling windows, usually 14 days. Counts include automated activity.", "",
             "| Window | Events | Unique count |", "| --- | ---: | ---: |"]
    for kind in KINDS:
        window = snapshot[kind]
        lines.append(f"| {kind} | {window['count']} | {window['uniques']} |")
    for key, label in (("referrers", "referrer"), ("paths", "path")):
        lines.extend(["", f"## Popular {key}", ""])
        for entry in snapshot[key]:
            lines.append(f"- {entry[label]} — {entry['count']} events, {entry['uniques']} unique")
        if not snapshot[key]:
            lines.append("No entries returned.")
    if baseline is not None:
        changes = compare(baseline, snapshot)
        lines.extend(["", f"## Daily changes since {baseline['observed_at']}", "",
                      "Pairs show events and daily uniques. Days can enter or leave the window.", ""])
        for kind in KINDS:
            lines.append(f"### {kind}")
            for change in changes[kind]:
                lines.append(f"- {change['date']} — {change['before']} → {change['after']}")
            if not changes[kind]:
                lines.append("- No daily changes.")
    lines.extend(["", "Unique counts cannot be added across days or windows. Traffic does not establish adoption."])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="Compare daily observations with a local snapshot")
    parser.add_argument("--snapshot", type=Path, help="Save a new local snapshot without overwriting")
    parser.add_argument("--json", action="store_true", help="Print the current observation as JSON")
    args = parser.parse_args()
    try:
        baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None
        if baseline is not None:
            validate(baseline)
        snapshot = collect()
        report = markdown(snapshot, baseline)
        if args.snapshot:
            with args.snapshot.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(snapshot, indent=2) + "\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not collect or save local traffic: {exc}\n")
    sys.stdout.write(json.dumps(snapshot, indent=2) + "\n" if args.json else report)


if __name__ == "__main__":
    main()
