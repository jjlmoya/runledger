"""GitHub Actions entry point. Inputs are passed as environment variables."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .report import render_report


def _boolean(name: str, default: str = "false") -> bool:
    value = os.environ.get("RUNLEDGER_ACTION_" + name, default).lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def main() -> int:
    try:
        workflow = os.environ.get("RUNLEDGER_ACTION_WORKFLOW", "")
        if not workflow:
            raise ValueError("workflow is required")
        path = Path(workflow).resolve()
        targets = os.environ.get("RUNLEDGER_ACTION_TARGETS", "").split()
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", target) for target in targets):
            raise ValueError("targets must be valid task names")
        jobs_text = os.environ.get("RUNLEDGER_ACTION_JOBS", "1")
        if not re.fullmatch(r"[0-9]+", jobs_text) or int(jobs_text) < 1:
            raise ValueError("jobs must be positive")
        jobs = int(jobs_text)
        no_cache, restore = _boolean("NO_CACHE"), _boolean("RESTORE")
        keep_going, summary = _boolean("KEEP_GOING"), _boolean("SUMMARY", "true")
        if no_cache and restore:
            raise ValueError("no-cache and restore cannot be combined")
        args = [sys.executable, *(["-I"] if sys.flags.isolated else []),
                "-m", "runledger", "run", str(path), *targets, "--json", "--jobs", str(jobs)]
        if no_cache:
            args.append("--no-cache")
        if restore:
            args.append("--restore")
        if keep_going:
            args.append("--keep-going")
        process = subprocess.run(args, capture_output=True, encoding="utf-8", check=False)
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            print("Runledger could not start the workflow. Check its configuration.", file=sys.stderr)
            return 2
        run_id, status = result.get("id"), result.get("status")
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            print("Runledger did not return a valid run ID.", file=sys.stderr)
            return 2
        if status not in ("succeeded", "failed", "interrupted"):
            print("Runledger returned an unexpected status.", file=sys.stderr)
            return 2
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                stream.write(f"run-id={run_id}\nstatus={status}\n")
        print(f"Runledger run {run_id}: {status}")
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary and summary_path:
            with open(summary_path, "a", encoding="utf-8") as stream:
                stream.write(render_report(run_id, path.parent, language="en"))
        return process.returncode
    except OSError:
        print("Runledger action could not read or write a required file.", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Runledger action: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
