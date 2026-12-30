"""GitHub Actions entry point. Inputs are passed as environment variables."""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import subprocess
import sys
import unicodedata
from pathlib import Path

from .bundle import bundle_timing, export_bundle
from .diagnose import diagnose_record, render_diagnosis
from .junit import render_junit_record
from .logs import task_log_paths
from .model import WorkflowError, load_workflow
from .report import render_report, render_workflow_diff
from .storage import show_run
from .timing import analyze_timing, budget_exit_code, run_timing, task_time_budget, wall_time_budget
from .workflow_diff import compare_workflows, workflow_from_git

_STREAM_LIMIT = 16 * 1024
_TOTAL_LIMIT = 64 * 1024
_ANNOTATION_LIMIT = 10


def _boolean(name: str, default: str = "false") -> bool:
    value = os.environ.get("RUNLEDGER_ACTION_" + name, default).lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def report_workflow_error(error: WorkflowError) -> None:
    """Report a safe workflow diagnostic without printing paths or command values."""
    code = error.code if re.fullmatch(r"[a-z_]{1,64}", error.code) else "invalid_workflow"
    location = error.location
    pointer = f" at {location}" if isinstance(location, str) and re.fullmatch(r"/[A-Za-z0-9_/-]{1,255}", location) else ""
    position = f" (line {error.line}, column {error.column})" if type(error.line) is int and type(error.column) is int else ""
    print(f"Runledger action: workflow validation failed: {code}{pointer}{position}", file=sys.stderr)


def annotate_failures(result: dict) -> None:
    """Emit bounded GitHub annotations without exposing task errors or logs."""
    failures = [task for task in result["tasks"] if task["status"] in ("failed", "interrupted")]
    for task in failures[:_ANNOTATION_LIMIT]:
        name = task["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", name):
            name = "unknown"
        code = task.get("returncode")
        detail = f" (exit code {code})" if type(code) is int else ""
        print(f"::error title=Runledger task {name}::{name} {task['status']}{detail}", flush=True)
    if len(failures) > _ANNOTATION_LIMIT:
        print(f"Runledger omitted {len(failures) - _ANNOTATION_LIMIT} additional task annotations.")


def show_failure_logs(result: dict, root: Path) -> None:
    """Print bounded log tails with GitHub workflow commands disabled."""
    token = secrets.token_hex(24)
    remaining = _TOTAL_LIMIT
    print(f"::stop-commands::{token}", flush=True)
    try:
        for task in result["tasks"]:
            if task["status"] not in ("failed", "interrupted") or remaining <= 0:
                continue
            name = task["name"]
            try:
                _, streams = task_log_paths(result["id"], name, root)
                for stream, path in streams:
                    size = path.stat().st_size
                    count = min(size, _STREAM_LIMIT, remaining)
                    with path.open("rb") as source:
                        source.seek(size - count)
                        content = source.read(count)
                    remaining -= len(content)
                    if not content:
                        continue
                    print(f"{name} - {stream}" + (" (tail)" if size > count else ""), flush=True)
                    decoded = content.decode("utf-8", errors="replace")
                    safe = "".join(char if char in "\n\t" or not unicodedata.category(char).startswith("C")
                                   else " " for char in decoded)
                    for line in safe.splitlines():
                        sys.stdout.buffer.write(("  | " + line + "\n").encode("utf-8"))
                    sys.stdout.buffer.flush()
            except (OSError, WorkflowError):
                print(f"Could not read saved logs for {name}.")
        if remaining <= 0:
            print("Log output limit reached.")
    finally:
        print(f"::{token}::", flush=True)


def main() -> int:
    try:
        workflow = os.environ.get("RUNLEDGER_ACTION_WORKFLOW", "")
        if not workflow:
            raise ValueError("workflow is required")
        path = Path(workflow).resolve()
        targets = os.environ.get("RUNLEDGER_ACTION_TARGETS", "").split()
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", target) for target in targets):
            raise ValueError("targets must be valid task names")
        force = os.environ.get("RUNLEDGER_ACTION_FORCE", "").split()
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) for name in force):
            raise ValueError("force must contain valid task names")
        try:
            load_workflow(path).plan(targets)
        except WorkflowError as exc:
            report_workflow_error(exc)
            return 2
        jobs_text = os.environ.get("RUNLEDGER_ACTION_JOBS", "1")
        if not re.fullmatch(r"[0-9]+", jobs_text) or int(jobs_text) < 1:
            raise ValueError("jobs must be positive")
        jobs = int(jobs_text)
        run_timeout = os.environ.get("RUNLEDGER_ACTION_RUN_TIMEOUT", "")
        if run_timeout:
            try:
                timeout = float(run_timeout)
            except ValueError as exc:
                raise ValueError("run-timeout must be a finite positive number") from exc
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("run-timeout must be a finite positive number")
        no_cache, restore = _boolean("NO_CACHE"), _boolean("RESTORE")
        keep_going, summary = _boolean("KEEP_GOING"), _boolean("SUMMARY", "true")
        include_graph = _boolean("INCLUDE_GRAPH")
        show_logs = _boolean("SHOW_LOGS")
        annotations = _boolean("ANNOTATIONS", "true")
        include_artifacts = _boolean("BUNDLE_INCLUDE_ARTIFACTS")
        review_workflow = _boolean("REVIEW_WORKFLOW")
        base = os.environ.get("RUNLEDGER_ACTION_BASE", "")
        timing_baseline = os.environ.get("RUNLEDGER_ACTION_TIMING_BASELINE", "")
        timing_pinned = _boolean("TIMING_BASELINE_PINNED")
        history_text = os.environ.get("RUNLEDGER_ACTION_TIMING_BASELINE_HISTORY", "")
        minimum_text = os.environ.get("RUNLEDGER_ACTION_TIMING_MIN_SAMPLES", "")
        def positive_count(value: str, name: str) -> int | None:
            if not value:
                return None
            if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) < 1:
                raise ValueError(f"{name} must be a positive integer")
            return int(value)
        history_count = positive_count(history_text, "timing-baseline-history")
        minimum = positive_count(minimum_text, "timing-min-samples")
        if minimum is not None and (history_count is None or minimum > history_count):
            raise ValueError("timing-min-samples requires a history limit at least as large")
        timing_bundle = os.environ.get("RUNLEDGER_ACTION_TIMING_BASELINE_BUNDLE", "")
        timing_digest = os.environ.get("RUNLEDGER_ACTION_TIMING_BASELINE_SHA256", "")
        limit_text = os.environ.get("RUNLEDGER_ACTION_MAX_REGRESSION", "")
        task_limit_text = os.environ.get("RUNLEDGER_ACTION_MAX_TASK_REGRESSION", "")
        baseline_timing = limit = task_limit = None
        if sum((bool(timing_baseline), bool(timing_bundle), timing_pinned, history_count is not None)) > 1:
            raise ValueError("choose one timing baseline: local, bundle, pinned or history")
        if timing_digest and not timing_bundle:
            raise ValueError("timing-baseline-sha256 requires timing-baseline-bundle")
        automatic_baseline = timing_pinned or history_count is not None
        if bool(timing_baseline or timing_bundle or automatic_baseline) != bool(limit_text or task_limit_text):
            raise ValueError("a timing baseline and at least one regression limit must be provided together")
        if timing_baseline or timing_bundle or automatic_baseline:
            if base:
                raise ValueError("timing-baseline cannot be combined with base")
            def parse_limit(value: str, name: str) -> float | None:
                if not value:
                    return None
                try:
                    number = float(value)
                except ValueError as exc:
                    raise ValueError(f"{name} must be a finite nonnegative number") from exc
                if not math.isfinite(number) or number < 0:
                    raise ValueError(f"{name} must be a finite nonnegative number")
                return number

            limit = parse_limit(limit_text, "max-regression")
            task_limit = parse_limit(task_limit_text, "max-task-regression")
            if not automatic_baseline:
                if timing_bundle:
                    portable = bundle_timing(timing_bundle, expected_sha256=timing_digest or None)
                    baseline_file, baseline_timing = portable["workflow_file"], portable["timing"]
                else:
                    baseline_record = show_run(timing_baseline, path.parent)
                    baseline_workflow = baseline_record.get("workflow")
                    baseline_file = baseline_workflow.get("file") if isinstance(baseline_workflow, dict) else None
                    baseline_timing = analyze_timing(baseline_record)
                if baseline_file != path.name:
                    raise ValueError("timing-baseline must belong to the same workflow file")
                if not baseline_timing["complete"] or (limit is not None and baseline_timing["wall_seconds"] is None):
                    raise ValueError("timing-baseline must have complete measurements")
        if review_workflow and (not base or not summary):
            raise ValueError("review-workflow requires base and summary")
        if include_graph and not summary:
            raise ValueError("include-graph requires summary")
        review = ""
        if review_workflow:
            comparison = compare_workflows(workflow_from_git(path, base), load_workflow(path))
            review = "\n" + render_workflow_diff(comparison, language="en")
        bundle_path = os.environ.get("RUNLEDGER_ACTION_BUNDLE_PATH", "")
        junit_path = os.environ.get("RUNLEDGER_ACTION_JUNIT_PATH", "")
        if include_artifacts and not bundle_path:
            raise ValueError("bundle-include-artifacts requires bundle-path")
        if bundle_path:
            bundle_path = str(Path(bundle_path).absolute())
            if any(char in bundle_path for char in "\r\n\0"):
                raise ValueError("bundle-path must be a single path")
            destination = Path(bundle_path)
            if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
                raise ValueError("bundle-path must name a new file in an existing directory")
        if junit_path:
            junit_path = str(Path(junit_path).absolute())
            if any(char in junit_path for char in "\r\n\0"):
                raise ValueError("junit-path must be a single path")
            destination = Path(junit_path)
            if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
                raise ValueError("junit-path must name a new file in an existing directory")
            if bundle_path and destination.resolve() == Path(bundle_path).resolve():
                raise ValueError("junit-path and bundle-path must be different")
        if no_cache and restore:
            raise ValueError("no-cache and restore cannot be combined")
        if no_cache and force:
            raise ValueError("no-cache and force cannot be combined")
        args = [sys.executable, *(["-I"] if sys.flags.isolated else []),
                "-m", "runledger", "run", str(path), *targets, "--json", "--jobs", str(jobs)]
        if run_timeout:
            args.append("--run-timeout=" + run_timeout)
        if base:
            args.append("--base=" + base)
        if no_cache:
            args.append("--no-cache")
        if restore:
            args.append("--restore")
        if keep_going:
            args.append("--keep-going")
        for name in force:
            args.append("--force=" + name)
        process = subprocess.run(args, capture_output=True, encoding="utf-8", check=False)
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            print("Runledger could not start the workflow. Check its configuration.", file=sys.stderr)
            return 2
        run_id, status = result.get("id"), result.get("status")
        if status == "no_tasks" and run_id is None and process.returncode == 0:
            output = os.environ.get("GITHUB_OUTPUT")
            if output:
                with open(output, "a", encoding="utf-8") as stream:
                    stream.write("run-id=\nstatus=no_tasks\n")
            print("Runledger: no tasks affected by the selected changes.")
            summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
            if summary and summary_path:
                with open(summary_path, "a", encoding="utf-8") as stream:
                    stream.write("# Runledger workflow skipped\n\nNo tasks were affected by the selected changes.\n")
                    stream.write(review)
            return 0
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
                if result.get("interruption") in ("run_timeout", "cancel_requested", "workflow_changed", "outputs_changed", "fingerprint_unverified"):
                    stream.write(f"interruption={result['interruption']}\n")
        print(f"Runledger run {run_id}: {status}")
        if junit_path:
            report = render_junit_record(result)
            with open(junit_path, "x", encoding="utf-8", newline="\n") as stream:
                stream.write(report)
            if output:
                with open(output, "a", encoding="utf-8") as stream:
                    stream.write(f"junit-path={junit_path}\n")
            print("Runledger JUnit report exported.")
        budget = task_budget = None
        selection = None
        if automatic_baseline:
            timing = run_timing(run_id, path.parent, baseline_pinned=timing_pinned,
                                baseline_history=history_count, min_samples=minimum, max_regression_seconds=limit,
                                max_task_regression_seconds=task_limit)
            selection = timing["baseline_selection"]
            budget, task_budget = timing.get("budget"), timing.get("task_budget")
            if history_count is not None:
                print(f"Runledger historical baseline: {len(selection['run_ids'])} samples ({selection['status']})")
                if output:
                    with open(output, "a", encoding="utf-8") as stream:
                        stream.write(f"timing-baseline-samples={','.join(selection['run_ids'])}\n")
            else:
                print(f"Runledger pinned baseline: {selection['id'] or 'unavailable'}")
                if output and selection["id"]:
                    with open(output, "a", encoding="utf-8") as stream:
                        stream.write(f"timing-baseline-id={selection['id']}\n")
        if automatic_baseline or baseline_timing is not None:
            current_timing = analyze_timing(result)
            if limit is not None:
                if not automatic_baseline:
                    budget = wall_time_budget(baseline_timing, current_timing, limit)
                print(f"Runledger timing budget: {budget['status']}")
                if output:
                    with open(output, "a", encoding="utf-8") as stream:
                        stream.write(f"timing-status={budget['status']}\n")
                        if budget["delta_seconds"] is not None:
                            stream.write(f"wall-delta-seconds={budget['delta_seconds']}\n")
            if task_limit is not None:
                if not automatic_baseline:
                    task_budget = task_time_budget(baseline_timing, current_timing, task_limit)
                print(f"Runledger task timing budget: {task_budget['status']}")
                if output:
                    with open(output, "a", encoding="utf-8") as stream:
                        stream.write(f"task-timing-status={task_budget['status']}\n")
                        if task_budget["tasks"]:
                            maximum = max(task["delta_seconds"] for task in task_budget["tasks"])
                            stream.write(f"max-task-delta-seconds={maximum}\n")
        if status != "succeeded":
            failed = [task["name"] for task in result["tasks"] if task["status"] in ("failed", "interrupted")]
            if failed:
                print("Failed tasks: " + ", ".join(failed))
            if annotations:
                annotate_failures(result)
            if show_logs:
                show_failure_logs(result, path.parent)
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary and summary_path:
            with open(summary_path, "a", encoding="utf-8") as stream:
                stream.write(render_report(run_id, path.parent, language="en", include_graph=include_graph))
                if status != "succeeded":
                    stream.write("\n" + render_diagnosis(diagnose_record(result), language="en"))
                stream.write(review)
                if selection and selection.get("mode") == "history":
                    stream.write(f"\nHistorical timing baseline: `{selection['status']}`  \n"
                                 f"Samples: {len(selection['run_ids'])}  \n")
                    for identifier in selection["run_ids"]:
                        stream.write(f"- `{identifier}`\n")
                elif selection:
                    stream.write(f"\nPinned timing baseline: `{selection['id'] or 'unavailable'}`  \n")
                if budget:
                    stream.write(f"\n## Timing budget\n\nStatus: `{budget['status']}`  \n"
                                 f"Maximum regression: {limit:g} s  \n")
                    if budget["delta_seconds"] is not None:
                        stream.write(f"Wall-time change: {budget['delta_seconds']:+g} s\n")
                    if budget["reason"]:
                        stream.write(f"Reason: `{budget['reason']}`\n")
                if task_budget:
                    stream.write(f"\n## Task timing budget\n\nStatus: `{task_budget['status']}`  \n"
                                 f"Maximum regression per task: {task_limit:g} s  \n")
                    if task_budget["reason"]:
                        stream.write(f"Reason: `{task_budget['reason']}`\n")
                    for task in task_budget["tasks"]:
                        if task["regressed"]:
                            stream.write(f"- `{task['name']}`: {task['delta_seconds']:+g} s\n")
        if bundle_path:
            bundle = export_bundle(run_id, bundle_path, path.parent, language="en", include_artifacts=include_artifacts)
            if output:
                with open(output, "a", encoding="utf-8") as stream:
                    stream.write(f"bundle-path={bundle_path}\nbundle-sha256={bundle['sha256']}\n")
            print("Runledger evidence bundle exported.")
        if process.returncode:
            return process.returncode
        return budget_exit_code(*(item for item in (budget, task_budget) if item is not None))
    except OSError:
        print("Runledger action could not read or write a required file.", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Runledger action: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
