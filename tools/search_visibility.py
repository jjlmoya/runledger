"""Measure Runledger's position in a sample of public GitHub repository searches."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from .distribution_report import REPOSITORY

QUERIES = (
    "python workflow runner",
    "python task runner",
    "python workflow caching",
    "local python workflow",
    "python pipeline runner",
    "python workflow runner in:description",
)
FOCUSED_QUERIES = (
    "python workflow runner csv",
    "python workflow cache",
    "python incremental workflow",
    "python script caching",
    "python pipeline caching",
    "python workflow dashboard",
)
SAMPLE_SIZE = 100


def search(query: str) -> dict:
    command = ["gh", "api", "--method", "GET", "search/repositories",
               "-f", f"q={query} is:public", "-f", f"per_page={SAMPLE_SIZE}"]
    response = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              check=True, timeout=60)
    data = json.loads(response.stdout)
    if (not isinstance(data, dict) or type(data.get("total_count")) is not int
            or data["total_count"] < 0 or type(data.get("incomplete_results")) is not bool
            or not isinstance(data.get("items"), list) or len(data["items"]) > SAMPLE_SIZE):
        raise ValueError("Invalid GitHub search response")
    if any(not isinstance(item, dict) or item.get("private") is not False for item in data["items"]):
        raise ValueError("Expected public repositories in search response")
    names = [item.get("full_name") for item in data["items"]]
    if not all(isinstance(name, str) and name for name in names):
        raise ValueError("Invalid repository names in search response")
    if len({name.lower() for name in names}) != len(names):
        raise ValueError("Duplicate repositories in search response")
    rank = next((index for index, name in enumerate(names, 1) if name.lower() == REPOSITORY.lower()), None)
    return {"total_count": data["total_count"], "sampled": len(names),
            "incomplete": data["incomplete_results"], "rank": rank}


def collect(queries: tuple[str, ...] = QUERIES) -> dict:
    return {"repository": REPOSITORY, "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sample_size": SAMPLE_SIZE, "queries": {query: search(query) for query in queries}}


def validate(snapshot: object, queries: tuple[str, ...] = QUERIES) -> datetime:
    if (not isinstance(snapshot, dict) or snapshot.get("repository") != REPOSITORY
            or snapshot.get("sample_size") != SAMPLE_SIZE or not isinstance(snapshot.get("queries"), dict)
            or set(snapshot["queries"]) != set(queries)):
        raise ValueError("Snapshot must match the repository, sample size and query set")
    try:
        observed = datetime.fromisoformat(snapshot["observed_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid observation time") from exc
    if observed.tzinfo is None:
        raise ValueError("Observation time must include a timezone")
    for result in snapshot["queries"].values():
        if not isinstance(result, dict):
            raise ValueError("Invalid search observation")
        total, sampled, rank = result.get("total_count"), result.get("sampled"), result.get("rank")
        if (type(total) is not int or total < 0 or type(sampled) is not int or not 0 <= sampled <= SAMPLE_SIZE
                or sampled > total or type(result.get("incomplete")) is not bool
                or (rank is not None and (type(rank) is not int or not 1 <= rank <= sampled))):
            raise ValueError("Invalid search counters or rank")
    return observed


def position(result: dict) -> str:
    if result["incomplete"]:
        return "incomplete search"
    if result["rank"] is not None:
        return f"#{result['rank']}"
    return f"not in first {result['sampled']}"


def markdown(current: dict, baseline: dict | None = None, queries: tuple[str, ...] = QUERIES) -> str:
    current_time = validate(current, queries)
    if baseline is not None and validate(baseline, queries) > current_time:
        raise ValueError("Baseline must not be newer than the current observation")
    lines = [f"# GitHub search visibility · {current['observed_at']}", "",
             "Public repository search, ordered by GitHub's default best match.", "",
             "| Query | Position | Results |" if baseline is None else "| Query | Baseline | Current | Results |",
             "| --- | --- | ---: |" if baseline is None else "| --- | --- | --- | ---: |"]
    for query in queries:
        result = current["queries"][query]
        cells = [f"`{query}`"]
        if baseline is not None:
            cells.append(position(baseline["queries"][query]))
        cells.extend([position(result), str(result["total_count"])])
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "Positions vary with GitHub indexing and search ranking. A missing position only means the repository",
                  "was absent from the sampled results. These observations do not measure visits or users."])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="Compare with a saved JSON observation")
    parser.add_argument("--snapshot", type=Path, help="Save a new JSON observation without overwriting")
    parser.add_argument("--json", action="store_true", help="Print the current observation as JSON")
    parser.add_argument("--focus", action="store_true", help="Measure specific workflow use cases instead of general queries")
    args = parser.parse_args()
    queries = FOCUSED_QUERIES if args.focus else QUERIES
    try:
        baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None
        if args.compare:
            validate(baseline, queries)
        current = collect(queries)
        report = markdown(current, baseline, queries)
        if args.snapshot:
            with args.snapshot.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(current, indent=2) + "\n")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not collect or save search visibility: {exc}\n")
    sys.stdout.write(json.dumps(current, indent=2) + "\n" if args.json else report)


if __name__ == "__main__":
    main()
