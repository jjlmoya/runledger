"""Report public GitHub distribution signals for Runledger."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys


REPOSITORY = "jjlmoya/runledger"
METRICS = ("stars", "forks", "open_issues_and_prs")


def github_json(endpoint: str, *, paginate: bool = False) -> object:
    command = ["gh", "api"]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    command.append(endpoint)
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
    return json.loads(result.stdout)


def collect() -> dict:
    repository = github_json(f"repos/{REPOSITORY}")
    if not isinstance(repository, dict) or repository.get("private") is not False:
        raise ValueError("Expected a public repository")
    pages = github_json(f"repos/{REPOSITORY}/releases?per_page=100", paginate=True)
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("Invalid GitHub release response")
    releases = []
    for page in pages:
        for release in page:
            if release["draft"]:
                continue
            releases.append({
                "tag": release["tag_name"],
                "published_at": release["published_at"],
                "assets": [{"name": asset["name"], "downloads": asset["download_count"]}
                           for asset in release["assets"]],
            })
    return {
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "repository": REPOSITORY,
        "stars": repository["stargazers_count"],
        "forks": repository["forks_count"],
        "open_issues_and_prs": repository["open_issues_count"],
        "releases": releases,
    }


def markdown(report: dict) -> str:
    lines = [f"# GitHub distribution report · {report['observed_at']}", "",
             f"Repository: {report['repository']}", "",
             f"- Stars: {report['stars']}", f"- Forks: {report['forks']}",
             f"- Open issues and pull requests: {report['open_issues_and_prs']}", "",
             "## Release downloads", ""]
    for release in report["releases"]:
        lines.append(f"### {release['tag']} · {release['published_at']}")
        lines.extend(f"- `{asset['name']}` — {asset['downloads']}" for asset in release["assets"])
        lines.append("")
    lines.append("Downloads include repeat and automated requests. They do not measure unique users.")
    return "\n".join(lines) + "\n"


def validate_snapshot(report: object) -> tuple[datetime, dict[tuple[str, str], int]]:
    """Validate a public snapshot before using its counters as a baseline."""
    if not isinstance(report, dict) or report.get("repository") != REPOSITORY:
        raise ValueError("Snapshot must describe the Runledger repository")
    try:
        observed = datetime.fromisoformat(report["observed_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Snapshot has an invalid observation time") from exc
    if observed.tzinfo is None:
        raise ValueError("Snapshot time must include a timezone")

    def count(value: object) -> bool:
        return type(value) is int and value >= 0

    if any(not count(report.get(metric)) for metric in METRICS) or not isinstance(report.get("releases"), list):
        raise ValueError("Snapshot has invalid counters or releases")
    assets = {}
    tags = set()
    for release in report["releases"]:
        if (not isinstance(release, dict) or not isinstance(release.get("tag"), str) or not release["tag"]
                or release["tag"] in tags or not isinstance(release.get("assets"), list)):
            raise ValueError("Snapshot has invalid or duplicate releases")
        tags.add(release["tag"])
        for asset in release["assets"]:
            if (not isinstance(asset, dict) or not isinstance(asset.get("name"), str) or not asset["name"]
                    or not count(asset.get("downloads"))):
                raise ValueError("Snapshot has invalid release assets")
            key = (release["tag"], asset["name"])
            if key in assets:
                raise ValueError("Snapshot has duplicate release assets")
            assets[key] = asset["downloads"]
    return observed, assets


def compare_snapshots(baseline: dict, current: dict) -> dict:
    before_time, before = validate_snapshot(baseline)
    after_time, after = validate_snapshot(current)
    if before_time > after_time:
        raise ValueError("Baseline must not be newer than the current observation")
    changes = []
    for tag, name in sorted(before.keys() | after.keys()):
        old, new = before.get((tag, name)), after.get((tag, name))
        if old == new:
            continue
        changes.append({"tag": tag, "name": name, "before": old, "after": new,
                        "delta": new - old if old is not None and new is not None else None})
    return {"baseline_at": baseline["observed_at"], "current_at": current["observed_at"],
            "metrics": {key: {"before": baseline[key], "after": current[key],
                              "delta": current[key] - baseline[key]} for key in METRICS},
            "assets": changes}


def comparison_markdown(comparison: dict) -> str:
    lines = ["## Change since baseline", "", f"Baseline: {comparison['baseline_at']}",
             f"Current: {comparison['current_at']}", ""]
    labels = {"stars": "Stars", "forks": "Forks", "open_issues_and_prs": "Open issues and pull requests"}
    for key, values in comparison["metrics"].items():
        lines.append(f"- {labels[key]} — {values['before']} → {values['after']} ({values['delta']:+d})")
    lines.extend(["", "### Changed release assets", ""])
    for asset in comparison["assets"]:
        if asset["before"] is None:
            detail = f"new, {asset['after']} downloads"
        elif asset["after"] is None:
            detail = f"removed, previously {asset['before']} downloads"
        else:
            detail = f"{asset['before']} → {asset['after']} ({asset['delta']:+d})"
        lines.append(f"- {asset['tag']} / `{asset['name']}` — {detail}")
    if not comparison["assets"]:
        lines.append("No release asset counters changed.")
    lines.extend(["", "Counter changes do not identify users or establish external adoption."])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print JSON for comparing observations")
    parser.add_argument("--compare", type=Path, help="Compare with a saved JSON snapshot")
    parser.add_argument("--snapshot", type=Path, help="Save the current observation as a new JSON file")
    args = parser.parse_args()
    try:
        baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else None
        if args.compare:
            validate_snapshot(baseline)
        report = collect()
        comparison = compare_snapshots(baseline, report) if args.compare else None
        if args.snapshot:
            validate_snapshot(report)
            with args.snapshot.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(report, indent=2) + "\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not collect or save distribution signals: {exc}\n")
    if args.json:
        output = {"current": report, "comparison": comparison} if comparison else report
        sys.stdout.write(json.dumps(output, indent=2) + "\n")
    else:
        sys.stdout.write(markdown(report))
        if comparison:
            sys.stdout.write("\n" + comparison_markdown(comparison))


if __name__ == "__main__":
    main()
