"""Retry one failed Tests run only when GitHub could not allocate its runners."""

import json
import os
import re
import subprocess
from collections.abc import Callable

_ALLOCATION_MESSAGE = "The job was not acquired by Runner of type hosted even after multiple attempts"


def eligible_run(run: dict, repository: str) -> bool:
    return (run.get("name") == "Tests" and run.get("event") == "push"
            and run.get("head_branch") == "main" and run.get("status") == "completed"
            and run.get("conclusion") == "failure" and run.get("run_attempt") == 1
            and (run.get("head_repository") or {}).get("full_name") == repository)


def allocation_failure(job: dict, annotations: list[dict]) -> bool:
    return (job.get("conclusion") == "cancelled" and not job.get("runner_name")
            and job.get("steps") == [] and any(
                item.get("annotation_level") == "failure" and item.get("message") == _ALLOCATION_MESSAGE
                for item in annotations))


def retry_if_eligible(repository: str, run_id: str, api: Callable) -> bool:
    """Leave test failures, cancellations and previously retried runs untouched."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) or not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("Invalid repository or run ID")
    base = f"repos/{repository}"
    run_path = f"{base}/actions/runs/{run_id}"
    if not eligible_run(api(run_path), repository):
        return False
    pages = api(f"{run_path}/attempts/1/jobs?per_page=100", paginate=True)
    jobs = [job for page in pages for job in page["jobs"]]
    failures = [job for job in jobs if job.get("conclusion") not in ("success", "skipped")]
    if not failures:
        return False
    for job in failures:
        check_url = job.get("check_run_url")
        check = re.fullmatch(r"https://api\.github\.com/repos/" + re.escape(repository) + r"/check-runs/([1-9][0-9]*)",
                             check_url, re.IGNORECASE) if isinstance(check_url, str) else None
        if check is None:
            return False
        if job.get("conclusion") != "cancelled" or job.get("runner_name") or job.get("steps") != []:
            return False
        annotations = api(f"{base}/check-runs/{check[1]}/annotations?per_page=100", paginate=True)
        if not allocation_failure(job, [item for page in annotations for item in page]):
            return False
    # Another operator may already have retried while annotations were read.
    if not eligible_run(api(run_path), repository):
        return False
    api(f"{run_path}/rerun-failed-jobs", post=True)
    return True


def github_api(path: str, *, paginate: bool = False, post: bool = False):
    args = ["gh", "api"]
    if paginate:
        args.extend(["--paginate", "--slurp"])
    if post:
        args.extend(["--method", "POST"])
    result = subprocess.run([*args, path], capture_output=True, text=True, check=True, timeout=60)
    return None if post else json.loads(result.stdout)


if __name__ == "__main__":
    retried = retry_if_eligible(os.environ["GITHUB_REPOSITORY"], os.environ["RUNLEDGER_FAILED_RUN_ID"], github_api)
    print("Retried hosted runner allocation failure." if retried else "No allocation failure eligible for retry.")
