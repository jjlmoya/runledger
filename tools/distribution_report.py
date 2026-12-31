"""Report public GitHub distribution signals for Runledger."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import subprocess
import sys


REPOSITORY = "jjlmoya/runledger"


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print JSON for comparing observations")
    args = parser.parse_args()
    try:
        report = collect()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not read GitHub distribution signals: {exc}\n")
    sys.stdout.write(json.dumps(report, indent=2) + "\n" if args.json else markdown(report))


if __name__ == "__main__":
    main()
