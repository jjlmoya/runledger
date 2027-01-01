# Runledger command reference

Runledger runs task workflows on your machine and keeps a searchable execution history. It is designed for small data pipelines, builds and experiments where you need to know what ran and which files changed.

Runledger requires Python 3.11 or newer. The core uses the standard library. CLI help, summaries and Markdown exports default to English. Use `--language es` for Spanish summaries and exports where the option is available. The run command also reports workflow validation errors in English. Some CLI messages currently use Spanish.

For a missing or invalid workflow, `doctor`, `preview`, `plan`, `run` and
`validate` report available diagnostic messages in English by default. An
unknown run ID is reported with the ID so you can check it against `history`.

## Set up your environment

On macOS or Linux, create and activate a Python 3.11 virtual environment.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
```

On Windows PowerShell, run

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

The commands below use `python` from the active virtual environment.

## Local dashboard

From the repository, run `python -m runledger dashboard` to open the interactive demo. The dashboard uses a temporary project with real tasks and removes it when you stop the server with Ctrl+C. It opens in English and the language selector switches to Spanish. The browser remembers the choice when local storage is available. Command logs retain their original language. Use `--no-browser` to print the address without opening a browser and `--port 8765` to choose a port.

For a browser-hosted example, [open the repository in GitHub Codespaces](https://codespaces.new/jjlmoya/runledger). The dev container starts the example dashboard on port 8765 and seeds a run. Keep the port private and stop the Codespace when finished to avoid continued usage charges. To start the same dashboard manually in a development container, run `python tools/start_codespace.py --foreground`.

When using a trusted HTTPS forwarding proxy, `--allowed-origin https://example.com` permits that exact origin and host in addition to the local addresses. The server still binds to the local interface. Only use a trusted proxy and restrict access to authorized users. Anyone with access to the dashboard can inspect its data and, with `--allow-run`, execute the configured workflow with the server's permissions.

To view an existing project's history in read-only mode, run

```sh
python -m runledger dashboard --root PROJECT_DIR
```

To enable change-impact analysis, specify the workflow file. Its directory becomes the project root.

```sh
python -m runledger dashboard --workflow examples/basic/workflow.json
```

When you use `--root` and `--workflow` together, they must refer to the same project directory. The project dashboard is read-only by default.

To enable execution of a trusted workflow, add `--allow-run`.

```sh
python -m runledger dashboard --workflow examples/basic/workflow.json --allow-run
```

Select **Run workflow** to execute the configured workflow with one worker. **Ignore cache** forces a fresh run. While the panel's run is active, history refreshes automatically. Choose **Cancel run** to request cancellation and retain the interrupted run in history. This button only cancels the run started by that request. Stopping the server also requests cancellation of its active run. The server reloads the workflow before each execution. Commands run locally with your permissions. `--allow-run` requires a workflow file.

Choose a **Target task** to run that task and its transitive dependencies. The default **All tasks** runs the entire workflow. Use **Refresh** to reload available targets after editing the workflow. A target removed from the workflow must be selected again before running.

Choose **Preview plan** to inspect the selected tasks, their dependencies and expected cache decisions. **Ignore cache** changes the preview to match a fresh run. Preview is available with `--workflow` in read-only mode and does not execute tasks or create project state. Decisions are predictions based on the files currently available. Tasks with pending dependencies are shown as waiting.

Select a failed or interrupted run in **History** and choose **Preview resume** to inspect reuse decisions. With `--allow-run`, **Resume selected run** starts a new run using the original targets. Completed tasks are reused only when their fingerprints and current outputs match. The source must belong to the configured workflow. Changed dependencies may add tasks to the new plan. The **Ignore cache** and target controls do not apply to resuming.

Set **Workers** to 1–16 for a new run or resume. The demo defaults to 2 and project mode to 1. Both previews show a possible schedule in rounds, respecting dependencies and exclusive resources. Rounds describe a feasible order and exclude cache decisions and actual task durations. The executor can start a ready task as soon as a worker and its resources are available.

With `--allow-run`, consult **Change impact** using paths, Git changes or a Git reference, then choose **Run affected tasks**. The panel recomputes the selection before execution and asks you to preview again if the workflow or selection changed. The run records the selected paths and affected tasks in history. If no tasks are affected, no run is created. The target control does not apply to change selection. Workers and cache settings still apply.

Choose **Preview affected plan** after checking impact to see the selected tasks, their prerequisites, expected cache decisions and possible resource-aware rounds. This preview is available in read-only mode. Changing the paths, workflow or Git selection requires a new impact check.

In any plan preview, choose a **Baseline run** and **Explain plan changes** to see which task fingerprints differ and which input paths changed. The comparison keeps the preview's target, worker and cache settings. It works in read-only mode and never runs tasks. The selector includes completed runs from the current history page and preserves the selected baseline when you change pages.

Choose **Check prerequisites** under **Workflow readiness** to inspect executables, environment variables, files and working directories. Issues include suggested fixes. The check reloads the workflow and never runs tasks.

The dashboard shows runs newest first, up to 30 per page. Use the status filter and page controls to browse older runs. Select a run in **Compare runs** before changing pages to keep it available for comparison with a run from another page. Active runs and history pruning can change page contents between refreshes. Select **Refresh** to include runs started from the terminal. The server listens only on the local interface. Project execution requires `--allow-run`.

Enable **Auto-refresh** to check history and the selected running task's output every three seconds while the tab is visible. The selection is preserved when available. Logs follow the end of the output if you are already at the bottom and retain your position when you are reading earlier lines. Disable auto-refresh to stop polling. You can also refresh output manually in the logs section.

Select a run and choose **Verify files** to compare its recorded inputs and outputs with the current files. The dashboard identifies changed, missing and unreadable files. Verification is read-only and can take time for large files.

When a workflow is configured, choose **Check reproducibility** to also compare the selected run against the current workflow and environment. The panel lists changed tasks and affected fields. It never executes project commands during this check.

For a successful run with fresh task measurements, select a worker count in **Estimate schedule** and choose **Estimate times**. The simulated intervals respect dependencies and exclusive resources. A changed workflow or cached task makes the estimate unavailable.

Choose **Compare 1–16 workers** in the same panel to view estimated durations as proportional bars, with speedup and time saved against the preceding worker count. The comparison uses the selected run and does not execute tasks.

Select a task to inspect its standard output and standard error. The dashboard displays the last 64 KB of each stream when a log exceeds that size. Cached tasks do not produce new logs. Output may contain sensitive data, so review it before sharing.

Under **Compare runs**, choose an earlier and a later run. The dashboard shows changed tasks, their statuses and affected paths. Command and environment values are excluded from the comparison.

## Your first workflow

Every `init` mode supports `--dry-run`. It validates the inputs and file
conflicts, then lists planned files and displays the generated workflow.
The target directory is not created and no project commands are executed.
Use `--dry-run --json` for structured output with `files`, `preserved` and
`workflow` fields. The preview can contain private command arguments.

```sh
runledger init my-project --template inventory --dry-run --language en
```

Remove `--dry-run` to create the files. File availability is checked again
at creation time.

### Inspect an existing CSV

From the folder containing your CSV, inspect the header and a sample of rows
before choosing columns for a report

```sh
runledger csv inspect measurements.csv
runledger csv inspect measurements.csv --rows 1000 --json
runledger init . --csv measurements.csv --group-by service --sum-column latency_ms --language en
runledger run workflow.json report --explain --language en
```

Replace `service` and `latency_ms` with names from the inspection. Omit
`--sum-column` for counts alone. Inspection reads UTF-8 CSV files, including
files with a byte order mark. It samples 100 data rows by default, up to 10000.
The output contains column names and counts of numeric, text and empty fields.
Types describe the sample only. Numeric identifiers are not necessarily
appropriate to sum. Inspection never writes files or prints row values.

CSV inspection and initialization default to comma-separated fields. For other
separators, pass the same `--delimiter` to both commands. Supported names are
`comma`, `semicolon`, `tab` and `pipe`. This also works with
`--csv-directory` and `--csv-glob`. Every file in a report uses the selected
separator.

Use `--delimiter auto` to detect the separator from up to 100 rows per file.
Detection requires a unique match and rejects batches with different separators.
For single-column or ambiguous files, select a separator explicitly. The
initializer records the detected separator in the generated workflow.

Preview the complete report before creating a project

```sh
runledger csv preview measurements.csv --group-by service --sum-column latency_ms --delimiter auto
```

The command reads the full file and prints Markdown without writing files.
Add `--json` for the summary or omit `--sum-column` to count rows only.
Group values appear in the output.

```sh
runledger csv inspect measurements.csv --delimiter semicolon
runledger init . --csv measurements.csv --delimiter semicolon --group-by service --sum-column latency_ms --language en
```

To create a starter project in a new or existing directory, run

```sh
python -m runledger init my-project
python -m runledger run my-project/workflow.json report --explain
```

This creates `workflow.json`, `tasks.py` and `sales.csv`, plus a README with instructions and a `.gitignore` when those files do not exist. Existing README and ignore files are preserved. If any of the three starter files already exists, initialization stops without overwriting it. The workflow uses `python` from the active environment. Change `sales.csv` and run again to see cache invalidation.

To create the failure recovery walkthrough from an installed package, use

```sh
python -m runledger init recovery-demo --template failure-recovery --language en
```

This template creates `process.py`, `rules.json`, `sales.csv` and `workflow.json`. Its README explains how to diagnose the intentional failure and resume after editing the rule. Existing template files are protected from overwrites. The default template is `sales`.

For an existing Python script, create only a workflow file from the project directory

```sh
python -m runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md
python -m runledger run workflow.json --explain --language en
```

The script is included as an input automatically. Repeat `--input`, `--output` and `--arg=VALUE` as needed. All file paths are project-relative. Caching is enabled when outputs are declared. Include all files that influence the result and review the generated command before running it. An existing `workflow.json` is never overwritten.

Use `--input-glob 'receipts/**/*.csv'` to track files discovered on each run, and `--exclude-glob 'receipts/drafts/**'` to exclude matching files. Quote patterns to prevent shell expansion. Use `--pass-env WAREHOUSE_ID` to require and inherit a variable without saving its value in the workflow. Changes to its value invalidate the cache. These options can be repeated and also work with `task add`. Explicit `--input` files remain tracked even when excluded by a glob.

Add another script task to an existing workflow

```sh
python -m runledger task add workflow.json publish --script scripts/publish.py --input build/report.md --output build/published.md --depends-on run
```

Append `--dry-run` to preview the generated task definition and validate the entire workflow without writing anything. This also works with `--module`. Add `--json` for machine-readable output. Omit `--dry-run` to save the task.

Repeat `--depends-on` for additional prerequisites. The workflow is validated before it is saved and is formatted with two-space indentation. Review the diff and avoid concurrent edits to the same file.

To rename a task and update its dependency references, preview the change first

```sh
runledger task rename workflow.json run collect --dry-run
runledger task rename workflow.json run collect
```

The command validates the entire workflow before saving. Existing run history keeps the original task names. Use `--json` to see which direct dependents were updated.

### Update an existing task

Preview the update first

```sh
runledger task update workflow.json publish --add-input data/labels.csv --set 'timeout=60' --dry-run
runledger task update workflow.json publish --add-input data/labels.csv --set 'timeout=60'
```

Use `--add-input`, `--remove-input`, `--add-output`, `--remove-output`, `--add-dependency` and `--remove-dependency` to edit lists. Repeat an option to edit multiple values. For any task field, use `--set FIELD=JSON` or `--unset FIELD` to remove an optional field. For example, `--set 'cache=true'` enables caching when outputs are declared. Quote JSON strings and arrays for your shell, such as `--set 'cwd="scripts"'`.

The full workflow is validated before saving. Conflicting edits, missing dependencies and invalid output paths are rejected. `--dry-run` works with read-only files, and `--json` returns the changed fields. Environment values in the change summary are redacted. Prefer `pass_env` for secrets.

To remove a task definition, preview the change first

```sh
runledger task remove workflow.json publish --dry-run
runledger task remove workflow.json publish
```

Tasks with dependents cannot be removed by default. Use `--cascade --dry-run` to list the task and its transitive dependents in removal order, then omit `--dry-run` to apply the change. At least one task must remain. Only definitions in the workflow are removed. Scripts, outputs and run history stay on disk. Use `--json` for a machine-readable result.

From the repository directory, try

```sh
python -m runledger plan examples/basic/workflow.json report
python -m runledger run examples/basic/workflow.json report
python -m runledger run examples/basic/workflow.json report
python -m runledger history --root examples/basic
```

To preview a wave-based schedule without executing commands or creating local state, run

```sh
python -m runledger plan examples/basic/workflow.json report --schedule --jobs 2 --json
```

Each wave respects dependencies, the worker limit and exclusive resources. The plan assumes each wave finishes before the next starts. During execution, a task may start earlier as soon as its dependencies and resources are available. The plan does not estimate durations or cache decisions.

To estimate elapsed time with a worker count using a previous run, use

```sh
python -m runledger run examples/basic/workflow.json report --no-cache
python -m runledger plan examples/basic/workflow.json report --estimate-from RUN_ID --jobs 2 --json
```

The estimate simulates dependency and resource constraints using recorded task durations. Selected tasks must have run fresh in the baseline. Changed workflow definitions, missing tasks and cached results make the estimate unavailable. The command exits with 1 when no estimate is available. Machine load, input changes and external services can affect actual durations.

The result includes the serial duration, estimated speedup, dependency critical path and total time assigned to each exclusive resource. These figures help explain why adding workers may have limited benefit. They exclude scheduling overhead.

To compare worker counts against the same baseline, use

```sh
python -m runledger plan examples/basic/workflow.json report --estimate-from RUN_ID --scale-to 6 --json
```

This compares 1 through 6 workers and reports the estimated time, speedup and seconds saved relative to the preceding count. The first count has no preceding saving. The limit must be between 1 and 64. Use `--scale-to` with `--estimate-from` and without `--jobs` or `--schedule`. The same baseline requirements apply. Estimates can vary non-monotonically because the scheduler prioritizes tasks in workflow order.

To export the selected tasks and their dependencies as Graphviz DOT, run

```sh
python -m runledger plan examples/basic/workflow.json report --dot > workflow.dot
```

The graph includes resource names and excludes commands and environment values. If Graphviz is installed, use `dot -Tsvg workflow.dot -o workflow.svg` to open a rendered view.

For a diagram that renders in GitHub Markdown, use Mermaid instead

```sh
python -m runledger plan examples/monorepo/workflow.json --mermaid
```

Paste the output into a fenced `mermaid` code block. Both graph formats accept target names and include their dependencies. Graph output cannot be combined with `--json`, `--schedule`, `--estimate-from`, `--scale-to` or `--jobs`.

The first run produces `examples/basic/build/summary.json` and `report.md`. The second reuses both results if inputs and outputs still match. Inspect a run with `python -m runledger show ID --root examples/basic`. A unique ID prefix is sufficient. Use `python -m runledger verify ID --root examples/basic` to check current files against recorded fingerprints and permissions. Older records may contain only fingerprints.

To find the longest dependency chain using recorded task durations, run

```sh
python -m runledger timing ID --root examples/basic --json
```

The result includes wall time, the sum of measured task durations and the critical path. The path accounts for dependencies and measured task time, including cache checks. Resource contention and worker limits can increase wall time. Incomplete runs or older records without enough dependency or duration data omit the critical path. A record marked successful is also incomplete if any task has an unsuccessful or unknown outcome. The JSON `invalid_outcomes` list identifies those tasks.

Use `python -m runledger timeline ID --root PROJECT_DIR` to draw task intervals on a shared time scale. Add `--json` for offsets in seconds, peak active tasks, busy time and idle time. These intervals use lifecycle event timestamps and include scheduling overhead. Skipped tasks have no interval. If a started task has no finish event, aggregate overlap metrics are unavailable. Older runs without an event journal cannot be plotted.

Export a complete timeline for a Chrome Trace Event Format viewer such as Perfetto with

```sh
python -m runledger timeline ID --root PROJECT_DIR --trace > trace.json
```

Open the JSON file in the viewer. Task intervals use microsecond timestamps relative to the run start. Lanes show overlap and do not identify operating-system threads. Skipped tasks are omitted, and incomplete timelines cannot be exported.

In the dashboard, select a completed run and choose **View timeline**. Select a task name in the chart to open its details. The timeline is loaded on demand.

For completed runs with sufficient data, the dashboard also shows the critical path above the dependency graph and outlines its tasks in gold.

To compare a run with a baseline, use

```sh
python -m runledger timing AFTER_ID --baseline BEFORE_ID --root PROJECT_DIR --json
```

The comparison reports changes in wall time, total task time, critical-path duration and individual task durations. Positive values mean the later run took longer. Tasks without a matching measurement have no delta. Cache hits, machine load and workflow changes can affect the measurements.

In the dashboard, compare two runs, enter a maximum increase under **Maximum increase per task (s)** and select **Check budget**. The result lists task deltas and highlights those exceeding the limit. The check uses the same comparability rules as the CLI and does not execute tasks.

To check a wall-time budget in CI, add `--max-regression 2` to allow at most two additional seconds. The command exits with 0 within budget, 1 for a regression, and 2 when the comparison is unavailable or the arguments are invalid. The JSON output includes a `budget` object. Both runs must have complete measurements, the same task names and outcomes, and matching worker and execution options. This prevents a cached run from masking a regression in a fresh run. The machine and external load can still affect results.

~~~sh
python -m runledger timing AFTER_ID --baseline BEFORE_ID --root PROJECT_DIR --max-regression 2 --json
~~~

Use `--max-task-regression 0.5` to fail when any individual task takes more than 0.5 additional seconds. It can be combined with `--max-regression` and also works with `bundle timing`. The JSON `task_budget` lists each task's delta and whether it exceeded the limit. The same comparability rules and exit codes apply.

Both budgets require the same workflow filename. A changed definition under that filename can still be compared if the task graph and execution conditions match. Records without a workflow filename cannot be used for a budget.

Use `--baseline-pinned` to select the most recent earlier pinned run with comparable measurements. The current run and later runs are excluded. The selection requires matching workflow filename, task graph, outcomes and execution options. A wall-time budget also requires a wall-time measurement. The JSON includes `baseline_selection` with the selected ID. If no comparable pin exists, the command exits with 2 and reports `no_comparable_pinned_run`.

~~~sh
runledger timing AFTER_ID --baseline-pinned --root PROJECT_DIR --max-task-regression 0.5 --json
~~~

`--baseline-pinned` and `--baseline` are mutually exclusive. Pin a reference first with `runledger pin BEFORE_ID --root PROJECT_DIR`.

For a median reference, use `--baseline-history N` with an optional `--min-samples M`.

~~~sh
runledger timing AFTER_ID --baseline-history 10 --min-samples 5 --root PROJECT_DIR --max-task-regression 0.5 --json
~~~

Runledger selects earlier comparable runs from the most recent matching workflow definition, up to N samples. It calculates the median independently for wall time, critical-path duration and each task. The JSON lists the selected IDs in `baseline_selection.run_ids`. The default minimum is three samples or N when N is smaller. If fewer than M samples are available, the command exits with 2 and reports `insufficient_comparable_history`. Choose one of `--baseline`, `--baseline-pinned` and `--baseline-history`.

The rolling history includes successful workflow executions even if a later budget check failed. A persistent slowdown can therefore become part of the median over time. Use a pinned baseline when you need a fixed release reference.

~~~sh
runledger timing AFTER_ID --baseline BEFORE_ID --root PROJECT_DIR --max-task-regression 0.5 --json
~~~

For a historical view, use `python -m runledger stats --root PROJECT_DIR --limit 50 --json`. It groups successful, fully measured runs by workflow hash, task outcomes, worker count and cache options. Each group reports minimum, median, nearest-rank p95 and maximum for wall time, critical path and each task. The limit applies to recent records examined, including skipped records. Groups with different cache outcomes remain separate. Use the sample count when interpreting percentiles.

Add `--inputs` to check each task's inputs against their recorded fingerprints and permissions. For example, `python -m runledger verify ID --root examples/basic --inputs --json` returns separate `files` and `inputs` checks. Input checks also compare symlink destinations, including links in parent directories. Only hashes of link information are recorded. Older records with inputs but no link fingerprints are `unverifiable` unless a change is detected. `unavailable_inputs` lists the affected tasks.

For a fuller reproducibility check, pass `--workflow examples/basic/workflow.json` alongside `--root examples/basic`. The workflow file must match the one recorded for the run. A different file is reported as changed even if its contents are identical. Records without a workflow identity are unverifiable. The check also compares inputs, the selected task plan, commands, executable fingerprints and the current task environment against the recorded run. Changed dependencies invalidate their consumers. When a dependency cannot be verified, its consumers are marked unverifiable and the result names the dependency. The `reproducibility` result lists affected fields, missing or non-file inputs, unavailable working directories, unavailable executable names and names of missing required environment variables without printing environment values or command arguments. No tasks are executed. This check is local to the original project and environment and cannot guarantee identical results from external services.

A successful run with inconsistent task, plan or declared-output metadata is also `unverifiable`. The JSON `record_issues` field identifies the inconsistencies. Use `audit` to check the wider ledger.

To install the command in your virtual environment, run

```sh
python -m pip install -e .
python -m runledger --help
```

Set `RUNLEDGER_HELP_LANGUAGE=es` in your environment to show Spanish help descriptions. This setting affects help text only.

Export the same statistics with `python -m runledger stats --root PROJECT_DIR --markdown --language en > timings.md`. The report includes run IDs and execution options for each group.

Runs made with `--resume` are grouped separately, even when no tasks were ultimately reused. Older records without execution options are skipped.

Different whole-run time limits also produce separate groups. The Markdown report and dashboard show the configured limit when present.

The dashboard also offers **Historical timings**. Select **Load timings** to view grouped wall-time and critical-path percentiles, then expand **Tasks** for per-task measurements. Refresh the panel after new runs to update the snapshot.

## GitHub Actions

Use `ci init --python-version 3.13` to select the interpreter for both dependency installation and task execution. The default is 3.11. A patch version such as 3.13.2 is also accepted. When configuring the action directly, set its `python-version` input to the same version used by `actions/setup-python`.

From the repository root, use `runledger ci init workflow.json --target report` to create `.github/workflows/runledger.yml`. Repeat `--target` for multiple tasks, or omit it to run all tasks. `--jobs` sets concurrency. The command validates the workflow and refuses to overwrite an existing Actions file. It reports required `pass_env` names so you can configure them explicitly in the job. Review the generated workflow and add dependency installation steps as needed. Avoid exposing secrets to untrusted pull request code.

Pass `--requirements requirements.txt` to add a Python dependency installation step before the action. The file must exist inside the repository. Include `.` in the requirements file if your project also needs to be installed. See the [release version checker](../examples/release-check/README.md) for a working example.

Add `--evidence` to generate an upload step for the run bundle and JUnit XML
report. The step also runs after a failed workflow when evidence is available.
Artifacts are retained for seven days. The bundle excludes console logs and
output file contents by default. Review its task names, paths and metadata before
sharing it. See the [GitHub Actions evidence guide](https://jjlmoya.github.io/runledger/use-cases/github-actions-workflow-evidence.html).

The generated workflow pins the Runledger action to the verified v0.8.15 release commit. To use a different release or fork, pass `--action-ref owner/repository@FULL_COMMIT_SHA` with a 40-character commit SHA. Check that the selected action supports the inputs used by the generated workflow.

Use the bundled composite action after checking out your project. It installs Runledger, runs the workflow and adds an English report to the job summary.

```yaml
name: Run workflow
on: [push]
permissions:
  contents: read
jobs:
  workflow:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: jjlmoya/runledger@e42436a328b942477f1fbc6a8171e3855fcceafe
        id: ledger
        with:
          workflow: workflow.json
          targets: report
          jobs: '2'
```

The root action is available from v0.6.0. Earlier releases use `jjlmoya/runledger/.github/actions/runledger@REF`, which remains supported. Pin the action to a full commit SHA for reproducible builds. The action accepts `workflow`, space-separated `targets`, `base`, `jobs`, `no-cache`, `restore`, `keep-going`, `summary` and `show-logs`. Boolean inputs use `true` or `false`. The `run-id` and `status` outputs identify the recorded run. A failed workflow fails the action step. The summary omits command arguments, environment values and console output, but includes task names and file paths. Review those before sharing.

Before starting a run, the action validates the workflow and target names. Invalid workflows report a diagnostic code and, when available, a JSON pointer or line and column. The diagnostic omits command arguments and environment values.

Set `force` to space-separated task names to rerun those tasks while keeping other valid cached results. The tasks must be in the selected plan. `force` cannot be combined with `no-cache`.

Set `base` to a Git revision to run tasks affected by changes since that revision. Ensure the checkout contains the revision, for example with `fetch-depth: 0`. If no declared tasks are affected, the step succeeds with `status=no_tasks` and an empty `run-id`. Only declared inputs, outputs and the workflow file participate in change detection. Use a full run when other files can affect the workflow.

Set `review-workflow: 'true'` with `base` and `summary: 'true'` to add a definition comparison to the job summary. The workflow file must exist at the base revision. The comparison omits command arguments and environment values.

To enforce a wall-time budget, pass `timing-baseline` with a recorded run ID and `max-regression` with the allowed increase in seconds. For example, run the action once with `no-cache: 'true'`, then pass its `run-id` to a second step using the same workflow and options. The baseline must exist in the project's local history. The `timing-status` and `wall-delta-seconds` outputs report the result. A regression fails the step with exit code 1. Incomparable measurements fail with code 2. The budget cannot be combined with `base` change selection.

Set `run-timeout: '60'` to limit the entire workflow to 60 seconds. A timeout interrupts active tasks and fails the step with exit code 124. The `interruption` output is `run_timeout` when the limit is reached. Use the same timeout for timing baselines and comparisons.

For a per-task limit, use `max-task-regression: '0.5'` with the same baseline. It can be used alone or with `max-regression`. The `task-timing-status` output gives the result and `max-task-delta-seconds` gives the largest task delta when comparable. Regressing tasks appear in the step summary when enabled. The same options work with a portable timing baseline.

For separate jobs, export a baseline with `bundle-path`, transfer the ZIP as an artifact, and pass its downloaded path as `timing-baseline-bundle` instead of `timing-baseline`. Supply `timing-baseline-sha256` from a trusted source to verify the archive. The bundle contains task dependencies and execution options for comparison. Older bundles without that context cannot serve as timing baselines. Use comparable runner hardware and operating systems for meaningful results.

For a persistent workspace, set `timing-baseline-pinned: 'true'` with a regression limit. The action selects the latest earlier comparable pin in the workflow directory and exposes `timing-baseline-id`. Add pins with `runledger pin ID --root PROJECT_DIR` before the action runs. The local ID, bundle and pinned options are mutually exclusive. If no comparable pin exists, the step exits with 2. Hosted runners usually start with a clean workspace, so use a transferred bundle when history is unavailable.

For a median baseline in a persistent workspace, set `timing-baseline-history: '10'` and `timing-min-samples: '5'` with a regression limit. The action exposes the selected run IDs as `timing-baseline-samples` and lists them in the step summary. The history option is mutually exclusive with the other baseline options. Insufficient comparable samples fail the step with 2.

Set `show-logs: 'true'` to print the tails of failed tasks' saved output in the job log. Each stream is limited to 16 KiB and the combined output to 64 KiB. Logs may contain secrets. Enable this option only when the job log is an appropriate place for that output.

Set `include-graph: 'true'` with `summary: 'true'` to include a Mermaid execution graph in the job summary. The graph shows task names, dependencies and recorded outcomes. It excludes commands, environment values and console output. Runs without a valid recorded dependency graph show an unavailable message.

Set `junit-path: ${{ runner.temp }}/runledger.xml` to export task results for a CI test dashboard. The `junit-path` output gives the absolute file path. The file is created for completed, failed or interrupted runs, and the step retains its original exit status. Use an `if: always()` step to upload the file after a failure. The destination must be a new file in an existing directory. A skipped change-selection run has no report.

Failed tasks also appear as GitHub error annotations by default. These include the task name and exit code when available, and omit commands, environment values and logs. Up to ten tasks are annotated per step. Set `annotations: 'false'` to disable them.

Set `bundle-path` to a new ZIP file in an existing directory to export portable evidence after a run, including failed runs. The `bundle-path` output contains the absolute path when export succeeds. The bundle excludes console logs. Use an artifact upload step with `if: always() && steps.ledger.outputs.bundle-path != ''` to retain it after the job. A skipped run produces no bundle. Existing files are never overwritten.

Set `bundle-include-artifacts: 'true'` with `bundle-path` to include output file contents. These files may contain sensitive data. The default is `false`. Downloaded outputs can be recovered with `runledger bundle unpack PATH NEW_DIRECTORY --sha256 DIGEST`.

When a bundle is exported, `bundle-sha256` contains its SHA-256 digest. Pass it to `runledger bundle verify PATH --sha256 DIGEST` to check the downloaded artifact against the original digest. Keep the digest in a trusted channel separate from the artifact.

Run history is stored in the checkout's `.runledger` directory. GitHub-hosted runners are ephemeral, so reuse across jobs requires explicitly saving and restoring the state. Only use `pass_env` for variables you intend to expose to tasks.

## Define a workflow

You can also install with `python -m pip install .` from the repository. The JSON file contains a `tasks` object. Each task requires an `argv` list containing the program and its arguments.

Use `"{python}"` as the first `argv` entry to run the same Python interpreter that is running Runledger. This works without a `python` command on `PATH` and keeps the workflow portable across machines. The token is only expanded in the executable position.

```json
{
  "tasks": {
    "build": {
      "argv": ["{python}", "build.py"],
      "inputs": ["build.py", "source.csv"],
      "outputs": ["result.json"],
      "cache": true,
      "timeout": 60,
      "total_timeout": 180,
      "retries": 2,
      "retry_delay": 3,
      "retry_codes": [75],
      "resources": ["test_db"]
    }
  }
}
```

- `depends_on` lists prerequisite tasks. An input produced by another task requires a direct or transitive dependency on its producer.
- `cwd` selects an existing working directory relative to the workflow directory, such as `"services/api"`. It defaults to the workflow directory. Relative executable paths and relative `PATH` entries are resolved from this directory. Declared inputs, outputs and glob patterns remain relative to the workflow directory. Changing `cwd` or its resolved symlink target invalidates cached results.
- `inputs` and `outputs` contain normalized file paths relative to the workflow directory. Use `/` between segments, as in `build/result.txt`. Repeated or trailing separators, `.` and `..` segments, paths outside the project and paths in Runledger's internal state are rejected. The same rules apply to `cwd`, which also accepts `.` for the workflow directory.
- Output files must have distinct paths. An output file cannot also be a parent directory of another output file.
- `python_imports` names an explicit input script whose statically imported local Python files are tracked recursively. The script directory, project root, `src` and project-relative `PYTHONPATH` entries are searched. `init --script` and `task add` enable this by default. Use `--no-python-imports` to opt out and declare inputs manually. Dynamic imports, third-party packages and non-Python files require explicit inputs. Tracked tasks use a temporary, empty bytecode cache location and disable bytecode writes. This prevents stale timestamp-based bytecode after rapid edits.

For a package entry point, use `-m` and set `python_imports` to its matching source file. Runledger also tracks the containing package initializers and their relative imports. The task working directory is searched for the module first.

```json
{
  "argv": ["{python}", "-m", "sales.report"],
  "inputs": ["sales/report.py", "data/sales.csv"],
  "python_imports": "sales/report.py",
  "outputs": ["build/report.md"],
  "cache": true
}
```

For a package invoked as `-m sales`, point to `sales/__main__.py`. For a `src` layout, install the package in the active environment or set a project-relative `PYTHONPATH` so Python can import it.

To generate a matching task, use `--module` with `init` or `task add`

```sh
runledger init . --module sales.report --output build/report.md --language en
runledger task add workflow.json publish --module sales.publish --input build/report.md --output build/published.md --depends-on run
```

The source must be unique in the project root or `src/`. For a `src/` module, the task sets `PYTHONPATH=src` explicitly. This conflicts with `--pass-env PYTHONPATH`, so omit that option for generated `src/` tasks. Use `--arg=VALUE` for module arguments. `--no-python-imports` disables import tracking when needed.
- `input_globs` adds sets of files, for example `["data/**/*.csv"]`. Patterns are root-relative and case-sensitive. `*` matches within one path segment and `**` matches zero or more directories. Matches are rediscovered on each run, so additions and removals invalidate the cache. Empty matches are allowed. Symlink directories, `.git` and `.runledger` directories are skipped. Matched files must resolve inside the project. Outputs matched by a pattern require a dependency on their producer, including outputs that do not exist yet or are reached through a file symlink. Use `verify ID --inputs` to check for changed matches.
- `input_excludes` removes matches from `input_globs`, for example `["data/tmp/**", "**/*.bak.csv"]`. It requires `input_globs` and uses the same pattern rules. Files listed explicitly in `inputs` remain tracked even if an exclusion matches them.
- Set `require_input_globs` to `true` to require at least one file for **each** input pattern after exclusions. Missing matches block the task before its command or cache reuse. Files produced by dependencies count once available. The default is `false`, so empty sets remain valid. Use `--require-input-globs` with `init --script` or `task add` to enable it.
- When a required pattern loses its matches after a successful run, `verify --workflow` marks the task and its dependents as changed. The result identifies the unmatched patterns and previously tracked matching paths when available.
- `cache` defaults to false and requires at least one output when enabled. Existing output hashes are checked before reuse. Missing or changed outputs cause the task to run again.
- On macOS and Windows, task names and output paths that differ only in case are rejected. Windows also rejects [reserved names and invalid characters](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file).
- `env` adds explicit environment variables. On Windows, names that differ only by case are rejected. Only `PATH` and, on Windows, `SYSTEMROOT` are inherited by default. The fingerprint includes the environment, executable, inputs and dependency results. Input fingerprints also track symlink destinations, including links in parent directories.
- `pass_env` lists required variables to inherit from the current process, for example `["API_TOKEN"]`. Set their values in your shell or secret manager before running. Missing variables block the task and are reported by `doctor` and `preview`. Names must be unique and cannot overlap with `env`, ignoring case. Values contribute to the environment fingerprint and are omitted from recorded provenance. Commands can still print secrets or write them to output files, so review logs and artifacts before sharing.
- `resources` lists exclusive resource names, such as `["test_db", "browser"]`. Tasks sharing a name wait for one another, including during retries and delays. Names are case-sensitive. Locks apply within one run. Tasks without shared resources can run in parallel with `--jobs`.
- `timeout` limits each attempt in seconds.
- `total_timeout` optionally limits the combined time spent on attempts and delays in seconds. It must be positive and applies when executing the command, after checking the cache. When the budget runs out, the task fails without starting another attempt. Process cleanup can add time.
- `retries` allows 0 to 10 retries after a nonzero exit code or timeout. The default is 0. Process startup errors and cancellations stop the task. When retries are enabled, each attempt is recorded in `attempts` and its output is appended to the task logs. Inspect attempts in the terminal, dashboard or Markdown report. Enable retries only when repeating the command is safe, since a failed attempt may have produced partial effects.
- `retry_delay` sets a fixed delay between attempts in seconds, from 0 to 3600. The default is 0. Cancellation can interrupt the delay. Runledger checks inputs again before starting the next attempt. The delay counts toward the task's total duration and falls outside its per-attempt `timeout`.
- `retry_codes` restricts retries to the listed exit codes. Without it, any nonzero code can be retried. An empty list allows retries only for timeouts. Codes must be distinct, nonzero integers. Timeouts are retried while attempts remain.

Use `run --jobs 2` to run up to two independent tasks at once. The default is 1. If a task fails, Runledger stops starting new tasks and waits for those already running. Declare dependencies for shared files and avoid concurrent external side effects. On interruption or timeout, Runledger terminates the task's process group on POSIX. On Windows it attempts to terminate the process tree using the system `taskkill` utility and falls back to the direct process if necessary. Detached processes or processes that cannot be terminated may continue running.

Add `--keep-going` to finish independent branches after a failure. Tasks depending on a failed or skipped task are marked `skipped` and record their blocking dependencies. The run exits with code 1 if any task fails. This option also works with `--jobs 1`.

Use `run --run-timeout 60` to limit the entire run to 60 seconds, including scheduling, cache checks and retry delays. When the limit is reached, active tasks are interrupted and no new tasks start. The record has status `interrupted` and `interruption: "run_timeout"`, and the CLI exits with 124. Completed verified tasks can be reused with `--resume ID`. Process cleanup may take additional time. The limit must be a positive finite number.

Runledger checks the workflow file before starting and while running. If its contents change, active tasks are interrupted and no new tasks start. The record uses `interruption: "workflow_changed"` and the CLI exits with 130. Reload the workflow before resuming. Formatting changes also change the file hash. Checks occur periodically and once more before a successful run is recorded.

Before recording success, Runledger also rechecks the contents and permissions of all completed task outputs. If an output changed or disappeared, the run is marked `interrupted` with `interruption: "outputs_changed"` and exits with 130. The local record lists affected tasks and paths in `changed_outputs`. Resume reuses only outputs that still match.

Runledger then rechecks task fingerprints against the current inputs, executable and environment. If a fingerprint changed or could not be checked, the run is marked `interrupted` with `interruption: "fingerprint_unverified"` and exits with 130. Inspect `fingerprint_checks` in the local record for affected tasks, reasons and changed or missing input paths. The dashboard and `verify --workflow` also show these paths. Resume checks fingerprints again.

The dashboard's selected-run status and local Markdown and HTML reports show the reason for known interruptions, including workflow changes, time limits, cancellation requests and abandoned runs.

Runledger searches the task's `PATH` for the executable and uses the resolved path for both fingerprinting and execution. Relative executable paths and `PATH` entries are interpreted from the task's working directory. On Windows, `PATHEXT` can be set in `env`. For `.bat` and `.cmd` files, invoke the interpreter explicitly. Explicit resolution avoids the search differences described in the [subprocess documentation](https://docs.python.org/3/library/subprocess.html#popen-constructor).

Commands run without a shell. Run only trusted workflows. Tasks have your user's permissions and can modify files or access the network.

## Restore and audit artifacts

To recover outputs from the local artifact store, use `--restore`.

```sh
python -m runledger run examples/basic/workflow.json report --restore --explain
```

This option may overwrite modified output files. Runledger verifies artifacts before restoring them and rejects destinations containing symbolic links. If an artifact is missing or damaged, the task runs again. New results from cache-enabled tasks are stored in `.runledger/objects/`. Older records may require a run with `--no-cache` to populate the artifact store.

Runledger stages all files before replacing any outputs. It checks for destination changes during staging and before each replacement, and preserves a conflicting file when it detects one. A staging failure leaves existing outputs untouched. If a replacement fails, Runledger attempts to restore the previous files and remove newly created outputs. If recovery also fails, the error identifies any retained `.runledger-backup-*` files for manual recovery. A process or machine crash can still interrupt the operation.

To list unreferenced artifacts, use `python -m runledger prune --root PROJECT_DIR`. Add `--apply` to delete them. Pruning preserves hashes referenced by the cache and history and stops if it cannot verify the records. Use `--json` for structured output.

Pruning also stops for incomplete runs, outputs that contradict their provenance, or cache entries without a matching origin run. Use `audit` to locate problems before inspecting the state manually.

Cache reuse checks that the fingerprint, outputs and permissions match the originating task. If the reference is invalid, the task runs again. Auditing and pruning also detect altered permissions.

To check local state integrity, use `python -m runledger audit --root PROJECT_DIR`. It checks history structure, standard output and error files, cache references and stored artifact hashes. Add `--json` for counts and structured issues. The command returns 1 for issues and 2 if it cannot access the state or another run is active. It holds the project lock during the check and does not modify records. Use `verify ID` to compare current project files with a particular run.

For recorded retry logs, the audit checks that attempt byte ranges are ordered and fit the current stdout and stderr files. Truncated or overlapping ranges are reported as `invalid_attempt_ranges`. Older attempts without ranges remain readable.

The audit also checks planned tasks and the origin of cached, restored and resumed task results. Missing, inconsistent or cyclic task references prevent history pruning. Resume and its preview also check the source chain before reusing a result and refuse broken references.

### Search run history

```sh
runledger history --root PROJECT_DIR --status failed --task build --limit 10 --json
runledger history --root PROJECT_DIR --status failed --limit 10 --offset 10
```

Repeat `--status` or `--task` to match any of the values in that filter. Status and task filters are combined. Task names match recorded tasks. Results are newest first, and pagination is applied after filtering. The history can change between requests while runs are active.

History compares timestamps as instants, including their time zones. Older timestamps without a zone are treated as UTC for ordering. Records with unreadable dates appear last.

### Remove old run history

Preview the runs selected for removal with

```sh
python -m runledger prune-runs --root PROJECT_DIR --keep 20
```

Add `--apply` to delete the selected run directories and their logs. The newest 20 runs are retained, along with pinned runs, cache origins and runs referenced by retained cached, restored or resumed tasks. The count can therefore exceed 20. Runledger checks ledger integrity first and refuses to remove directories containing unknown files. It leaves project outputs and stored artifacts in place. Use `prune` separately to preview unreferenced artifacts.

Add `--older-than-days 30` to retain every run started within the last 30 days as well. A run is eligible for deletion only when it is older than the UTC cutoff and outside the newest `--keep` runs. Pins and references still protect it. The preview and JSON show the cutoff. The age must be a positive whole number of days.

```sh
runledger prune-runs --root PROJECT_DIR --keep 20 --older-than-days 30 --json
```

Pin a baseline or important investigation before pruning. Use a full run ID or a unique prefix of at least four characters.

```sh
runledger pin RUN_ID --root PROJECT_DIR --note "Release baseline"
runledger pins --root PROJECT_DIR --json
runledger unpin RUN_ID --root PROJECT_DIR
```

Pins also protect the runs that a pinned run depends on for cached or resumed results. Unpinning makes a run eligible for future pruning if no other retention rule protects it. Repeating `pin` preserves the original note. An invalid pin index or missing pinned run is reported by `audit` and blocks cleanup.

In the dashboard, enable **Pinned only** to browse the saved references. Pinned rows show their notes. The project dashboard remains read-only, so use the CLI to add or remove a pin.

To release older cache origins, preview `runledger prune-cache --root PROJECT_DIR --keep 100` and add `--apply` to remove the selected cache entries. Entries are ordered by the start time of their source run, and `--keep 0` clears the cache. Existing runs and project outputs remain intact, though removed entries can no longer be reused. Then preview `prune-runs` and `prune` to reclaim unreferenced history and artifacts. Each step requires a separate `--apply` to delete anything.

Deletion is permanent. If cleanup is interrupted, `audit` reports unfinished staging directories and blocks further pruning. Preview recovery and then restore any intact staged entries with

```sh
runledger recover-prune --root PROJECT_DIR --json
runledger recover-prune --root PROJECT_DIR --apply
runledger audit --root PROJECT_DIR
```

Recovery checks staged records and cache origins, refuses existing destinations and removes only empty staging directories after moving entries back. It cannot recreate files already deleted. Unknown files or conflicting destinations require manual review. The apply command returns 1 if the subsequent audit still reports issues.

## Preview cache decisions

To preview cache reuse without running commands, use

```sh
python -m runledger preview examples/basic/workflow.json report --json
python -m runledger preview examples/basic/workflow.json report --no-cache --json
```

The preview reports `cached`, `execute`, `deferred` or `blocked`. A task is deferred if a dependency must run first. Missing inputs, executables or working directories block a task. For working directories, the reason is `working_directory_missing` or `working_directory_not_directory`, and the path is included. Its dependent tasks are also marked `blocked` with reason `dependency_blocked` and the names of the blocking dependencies. The preview reflects current state and may change before execution.

For `unavailable_input`, JSON includes an `issues` list with each path and its `input_missing` or `input_not_file` code. The text view also lists these paths.

Use `--no-cache` to preview a forced run. Cache-enabled tasks receive the reason `forced` and their dependents remain deferred. This option cannot be combined with `--restore` or `--resume`.

To repeat a specific task, add `--force TASK` to `run` or `preview`. Repeat the option for multiple tasks. For example, `runledger run workflow.json report --force summarize` reruns `summarize` and reuses other results when their fingerprints still match. Forced tasks also bypass resume and restoration. Each must be in the selected plan, and `--force` cannot be combined with `--no-cache`.

Add `--restore` to preview to check artifacts that `run --restore` could recover. The `restorable` status indicates a viable restoration without writing files. The preview uses verified artifact fingerprints and permissions to predict downstream cache hits, including inputs matched by globs. Tasks whose dependencies must execute remain deferred. If a valid artifact is unavailable, the task is marked for execution.

To see cache decisions during a run, use

```sh
python -m runledger run examples/basic/workflow.json report --explain
```

History and `run --json` include `cache.reason` and `cache.paths` for each task. Possible reasons include `hit`, `missing_entry`, `invalid_entry`, `unreadable_entry`, `missing_outputs`, `changed_outputs`, `unreadable_outputs`, `disabled`, `forced`, `restored` and `artifact_unavailable`. A `not_checked` record indicates that the task failed before checking the cache. `missing_entry` may indicate a new fingerprint.

After a command finishes, Runledger checks inputs and the executable again. If it detects changes, it marks the task as failed and does not cache the result. Files written by the command remain available for inspection. The check compares the initial and final states.

Runledger also repeats this check before accepting a cached, restored or resumed result. If inputs changed during restoration, the restored files may remain on disk and the task is marked failed.

### Explain changes before running

Compare the current workflow with a recorded run without executing commands or writing state.

```sh
python -m runledger explain examples/basic/workflow.json report --against ID
python -m runledger explain examples/basic/workflow.json report --against ID --json
python -m runledger explain examples/basic/workflow.json report --against ID --restore
```

The comparison lists changed fingerprint fields and input paths. Environment and command values are omitted. With `--restore`, the comparison uses verified artifact fingerprints to predict downstream reuse without writing files. A dependent task is deferred when its predecessor would run, because its new outputs are unknown. Missing inputs or older records without provenance can make comparison unavailable. The baseline must belong to the workflow's project directory.

Caching depends on declaring all relevant inputs. Tasks that depend on the clock, external services or other changing state generally need `cache: false`. Use `--no-cache` to force a run.

## Check local prerequisites

Before running a workflow, use `doctor` to check executable resolution and file paths for the selected tasks and their dependencies.

~~~sh
python -m runledger doctor examples/basic/workflow.json report --json
python -m runledger doctor examples/basic/workflow.json report --hints --language en
~~~

The check uses each task's environment and the same executable resolution rules as execution. Missing external inputs and executables are reported as issues. An input that another selected task will produce is marked `generated` when it does not yet exist. Existing directories where files are expected are also reported.

Add `--hints` for suggested fixes in text or as a `hint` field on each JSON issue. Use `--language en` or `--language es` to select the hint language. Suggestions do not change files or reveal environment values.

Each input glob that matches no files after exclusions produces an `input_glob_empty` warning. Check the pattern for spelling errors or confirm that files will arrive before running. Declared outputs from dependencies count as matches even before they are created. Warnings appear in the JSON `warnings` list and in the dashboard's **Workflow readiness** panel. They do not block execution or change the exit code.

The command does not launch tasks or create local state. It may read Python source to inspect configured static imports. A `ready` result describes the current filesystem and executable search path. Executables and working directories supplied by declared dependencies are identified as generated in the JSON task details. Their availability and executable permissions still depend on the producer succeeding. The command exits with 0 when ready, 1 for prerequisite issues and 2 for an invalid workflow or invocation.

## Validate a workflow

Compare two workflow definitions without running either one.

~~~sh
python -m runledger workflow-diff before.json after.json --json
python -m runledger workflow-diff --base origin/main workflow.json --markdown --language en
~~~

With `--base`, Runledger reads the workflow from that Git commit and compares it with the current file. The reference must exist locally. The command leaves the working tree unchanged.

The result lists added, removed and changed tasks, changed field names, execution plans, and downstream tasks affected in each definition. Command arguments and environment values are omitted. Formatting changes can alter the file hash without changing tasks.

Use `--markdown --language en` to export a review report. Add `--check` to exit with 1 when tasks or their plan change and 0 when definitions are equivalent. Invalid workflows exit with 2.

```sh
python -m runledger validate examples/basic/workflow.json --json --language en
```

To obtain the schema for your editor, run `python -m runledger schema`. It is also available in [runledger/workflow.schema.json](../runledger/workflow.schema.json).

The schema describes the document structure. Runledger additionally checks paths, dependencies and cycles.

An optional `$schema` string points editors to the workflow schema. `init` includes the public schema URL. For offline editing, save the output of `runledger schema` to a local file and set `$schema` to its relative path. Runledger treats the reference as metadata and never fetches it.

Workflow files must be UTF-8. JSON strings must contain valid Unicode characters. Unpaired surrogate escapes are rejected during validation, before any task starts.

Validation checks the document, paths and dependencies without running commands or creating records. It returns `valid`, `diagnostics` and, for a valid workflow, `order`. A diagnostic includes `code`, `message` and `location` as a JSON pointer when known. Syntax errors also include `line` and `column`. Validation reports the first error and exits with code 2 for an invalid document.

Diagnostics and text output default to English. Use `--language es` for Spanish. Diagnostic codes and JSON pointers are identical in both languages, so integrations can safely match on codes.

## Receive run events

Use `--events` to read progress from another program. Each standard-output line contains a UTF-8 JSON object and is sent as the event occurs.

```sh
python -m runledger run examples/basic/workflow.json report --events
```

All events include `schema_version` set to `1`, `event`, `run_id` and a UTC `timestamp`. `run_started` includes `jobs` and the ordered `tasks` list. `task_started` includes `task`. `task_finished` includes `task`, `status`, `elapsed_seconds` and `returncode`. A skipped task may emit only `task_finished`. `run_finished` includes `status` and is emitted after the final record is saved. Parallel tasks may finish in any order.

If change selection finds no tasks, `run_skipped` is emitted with `status: "no_tasks"` and `run_id: null`. A process failure or interruption may leave the sequence incomplete. Command output is saved in task logs. Check the process exit code for invocation errors or cancellation. `--events` and `--json` are mutually exclusive.

To obtain the event schema for validation in another tool, run

```sh
python -m runledger schema --events
```

The schema uses JSON Schema Draft 2020-12. Validate each line separately. The workflow schema remains available through `python -m runledger schema`.

To retrieve events from a completed run, use

```sh
python -m runledger events ID --root PROJECT_DIR
```

Events are stored in `.runledger/runs/ID/events.jsonl` even when the run does not use `--events`. The command checks the sequence against the record before emitting it. `audit` also detects missing, damaged or inconsistent files. Artifact pruning stops if the event history is inconsistent. Older runs lack this history. Integrity checks detect local inconsistencies and do not provide a cryptographic signature.

## Share a run bundle

```sh
python -m runledger bundle export ID run.zip --root PROJECT_DIR
python -m runledger bundle verify run.zip --json
python -m runledger bundle inspect run.zip --json
python -m runledger bundle diff before.zip after.zip --markdown
```

The ZIP contains a summary, report, hash manifest and event history when available. Commands, environment values and output file contents are excluded by default. Paths and task names are included. Add `--include-logs` to `bundle export` only if you intend to share console output, which may contain secrets.

Add `--include-artifacts` to include output contents. These files can contain sensitive data. The bundle stores each distinct content hash under `artifacts/SHA256`, and the summary maps project paths to those hashes. Runledger uses the local object store or a current output that still matches the recorded hash. Export fails if any content is unavailable or exceeds the bundle limits. Verification checks the artifact contents against both the manifest and the summary. Bundles are never extracted automatically.

To extract the verified outputs into a new directory, run

```sh
python -m runledger bundle unpack run.zip recovered --sha256 DIGEST
```

The destination must not exist and its parent must exist. Extraction checks all output paths for portable names and conflicts before writing. Files receive owner-only permissions where supported. Add `--preserve-modes` to apply the recorded permissions, including executable bits. Only output files are extracted. Use a digest from a trusted channel to authenticate the exact archive.

Export prints the ZIP's SHA-256 digest and includes it in `--json` output. Share the digest through a trusted channel, then verify the exact archive with `runledger bundle verify run.zip --sha256 DIGEST`. Without a trusted digest, the internal hashes detect corruption but cannot establish who created the package.

`bundle inspect` verifies the package and shows its status and tasks. With `--json`, it also returns output fingerprints and summary metadata. It never displays console output. `bundle diff` compares two verified packages and accepts `--json` or `--markdown`. It compares statuses, fingerprints and recorded outputs. When both packages contain execution context, it also identifies changes to the workflow filename, dependency graph and execution options. The `context_changes` field lists affected tasks and option names. The `context_values` field and Markdown report show their before and after values. Detailed provenance and workflow configuration are excluded from bundles, so some differences are reported as unknown.

When both packages contain timing context, `bundle diff` also reports wall-time, critical-path and task-duration changes. Its `timing_comparability` field identifies differing workflows, task graphs, execution options or outcomes. Treat deltas from incomparable runs as observations only. Older packages without timing context remain usable for the other comparisons.

Use `runledger bundle timing run.zip --sha256 DIGEST --json` to inspect timing data and execution conditions without extracting the archive. This requires a bundle with timing context. Older bundles remain verifiable and inspectable.

To open a shared run in a trace viewer such as Perfetto, export its verified event journal with

```sh
runledger bundle trace run.zip --sha256 DIGEST > trace.json
```

The command requires a complete, reliable timeline. It writes Chrome Trace Event Format JSON and omits console logs.

Compare two verified bundles and enforce a wall-time budget from any machine with the archives available.

~~~sh
runledger bundle timing after.zip --baseline before.zip --sha256 AFTER_DIGEST --baseline-sha256 BEFORE_DIGEST --max-regression 2 --json
~~~

The command exits with 0 within budget, 1 for a regression or invalid bundle, and 2 for an unavailable comparison or invalid options. The budget requires matching workflow filenames, task graphs, execution conditions and task outcomes. Omit `--max-regression` for a comparison without a gate. The JSON includes the comparison, comparability and, when requested, the budget result.

Both commands can check trusted archive digests before showing results.

```sh
runledger bundle inspect run.zip --sha256 DIGEST --json
runledger bundle diff before.zip after.zip --before-sha256 BEFORE_DIGEST --after-sha256 AFTER_DIGEST --markdown
```

Each digest is optional. A mismatch or malformed digest returns exit code 1. Obtain the expected values through a trusted channel.

To read the original Markdown report without extracting the archive or accessing the project, run

```sh
runledger bundle report run.zip --sha256 DIGEST
```

The command verifies the entire bundle before writing the recorded report to standard output. Add `--json` for the report and verification metadata in a JSON object. The report retains the language chosen at export.

To export the recorded dependency graph as Mermaid without extracting the bundle, run

```sh
runledger bundle graph run.zip --sha256 DIGEST --language en > graph.mmd
```

The graph includes task names, outcomes and dependencies. Add `--json` for verification metadata and the graph text. Bundles without dependency context cannot provide a graph.

To render a new self-contained HTML report from the verified bundle, run

```sh
runledger bundle report run.zip --html --language en --sha256 DIGEST > report.html
```

HTML uses the bundle's summary and event history when available. It excludes console logs and artifact contents even when the bundle includes them. The workflow fingerprint is omitted because it is not part of the portable summary.

New bundles preserve known interruption reasons. Both the saved Markdown report and the HTML rendered from the bundle show the reason. Older bundles remain readable and may lack this detail.

Verification works without the project and without extracting the ZIP. It checks hashes, structure and journal consistency. Packages allow up to 16 MiB per file and 64 MiB in total. The destination must be a new file. Hashes detect accidental changes and do not establish who created the package.

## Cancel a running workflow

From another terminal, find the run ID with `python -m runledger history --root PROJECT_DIR` and request cancellation with

```sh
python -m runledger cancel ID --root PROJECT_DIR
```

The request is accepted only for the run holding the project lock. Runledger stops starting tasks, interrupts active processes and records the run as `interrupted`. The run command exits with code 130. POSIX process groups are terminated and Windows attempts to terminate the process tree. Detached processes or processes that cannot be terminated may continue running. A request arriving as the run finishes may be too late to stop it.

Resume completed tasks with `run WORKFLOW --resume ID`. The request is recorded in the run directory.

## Resume a run

After a failure, use `python -m runledger run WORKFLOW --resume ID`. Runledger reuses completed tasks whose files and fingerprints still match. Tasks without verifiable outputs run again. This option supports `--jobs` and is incompatible with `--no-cache`.

Without explicit targets, resuming uses the source run's requested targets, or its recorded plan if it ran all tasks. Newly added unrelated tasks are excluded. You can supply targets explicitly to choose a different plan. The preview uses the same selection.

The project lock protects selection of the source run and the new run's references from concurrent history pruning.

To inspect which tasks would resume without executing commands, use `python -m runledger preview WORKFLOW --resume ID`. You can combine it with `--restore` and `--json`.

## History and logs

### Diagnose a failed run

~~~sh
python -m runledger diagnose ID --root PROJECT_DIR
python -m runledger diagnose ID --root PROJECT_DIR --language en
python -m runledger diagnose ID --root PROJECT_DIR --json
python -m runledger diagnose ID --root PROJECT_DIR --markdown --language en
~~~

The diagnosis lists failed, interrupted, skipped and unrecorded tasks. For skipped tasks it follows recorded blocking dependencies back to their failed or interrupted causes. A `causes_unresolved` value of `true` means some links could not be established. `not_recorded` means the task was in the plan but has no task record, as can happen after a fail-fast stop. Older runs without a saved plan report only recorded tasks and set `plan_recorded` to `false`.

If a task's executable cannot be resolved, the local diagnosis reports `unavailable_executable` and includes its basename when available. Check the task's `argv` and `PATH`. Portable diagnoses retain the failure category and omit the executable name.

If the working directory is missing or is not a directory, the local diagnosis reports `unavailable_working_directory` with `directory_status` and the project-relative directory when available. Check `cwd` before retrying. Portable diagnoses retain only the failure category.

For an interrupted run, the diagnosis also shows the recorded run-level reason, even if every task finished. Local diagnostics can list affected tasks and paths for final integrity checks. Portable Markdown includes the reason and omits local paths.

When a saved plan is available, unrecorded tasks also list `prerequisite_failures` found by following the recorded dependency graph. These are failed or interrupted prerequisites, and do not imply that the task was explicitly skipped. `prerequisites_unresolved` indicates incomplete links or cycles. Older runs without a dependency graph omit these fields.

Use `runledger bundle diagnose run.zip --sha256 EXPECTED_DIGEST --markdown --language en` to diagnose a verified package without local history. Use `--json` for structured output. New packages include failure categories, retry outcomes and recorded blocking links. Commands, environment values, exception text and local diagnostic details are excluded from this metadata. Older packages remain readable with fewer details.

The version 1 JSON output includes failure categories and exit codes where available. It excludes command arguments, error text and console logs. Use `logs ID TASK --stream stderr` to inspect a failed command's output locally. The command exits successfully when the diagnosis can be read, even if the workflow failed.

Use `--language en` for English terminal diagnostics or Markdown reports. Local terminal output includes safe diagnostic details and suggested checks when available. JSON fields and codes remain unchanged.

The Markdown format provides a compact, shareable table of causes and suggested checks for recorded failure categories and interruption reasons. Suggestions omit local paths, variable names and log contents. GitHub Actions includes the report in the job summary when a run fails or is interrupted and `summary` is enabled.

Local text and JSON diagnostics also show missing environment variable names, unavailable file paths and changed snapshot fields when recorded. When input contents, permissions or glob matches change during a task, diagnostics include the affected paths. Changed dependency outputs are listed by dependency name and path. The dashboard displays these details too. Environment values are never included. Markdown omits these local details for sharing.

In the dashboard, select a failed or interrupted run and choose **Diagnose failures**. Select a failed task in the result to open its details and logs. Skipped tasks show their recorded causes.

Records live in `.runledger/runs/` inside the workflow directory. Each record includes status, fingerprints and paths to standard output and error files. Each run records the workflow file fingerprint and the options used. Each task includes its arguments, input fingerprints and permissions, dependencies, platform and environment fingerprint. Environment variables are recorded by name and a combined fingerprint, without their values.

Before a task uses a dependency and after its command finishes, Runledger checks that the dependency's recorded output files still match their fingerprints and permissions. If they changed or disappeared, the task fails and its result is not cached. Declare file inputs as well to track files outside the dependency's outputs.

Arguments are stored in local provenance. Avoid putting secrets in them and review logs before sharing. Timeout messages omit command arguments.

To read `stdout` and `stderr` for a task, use the run ID and task name.

```sh
python -m runledger logs ID TASK --root PROJECT_DIR
python -m runledger logs ID TASK --stream stderr --root PROJECT_DIR
```

Both streams are shown by default. Cached tasks have no new logs in that run. Logs may contain sensitive data, so review them before sharing.

If retries were configured, add `--attempt N` to read only that attempt's bytes. For example, `python -m runledger logs ID TASK --attempt 1 --stream stderr --root PROJECT_DIR`. Older records without attempt ranges remain available through `logs` without `--attempt`. This option is incompatible with `--follow`.

In the dashboard, the **Attempt** selector shows each attempt separately. The view displays up to the last 64 KB of each selected stream.

You can also inspect a running task with `logs ID TASK` to see the output available at that moment. In the dashboard, select the task and choose **Refresh output** for another snapshot.

To follow a stream in the terminal until the task finishes, use `python -m runledger logs ID TASK --stream stdout --follow --root PROJECT_DIR`. You can also follow `stderr`. Press Ctrl+C to stop following. If a record was left open after an interruption, stop the follow command manually.

Use `--changed-only` with `diff` or `bundle diff` to hide tasks confirmed unchanged. Tasks with incomplete evidence remain visible as unknown. JSON includes the number omitted in `task_filter`. Run-level fields and timing still describe the full comparison.

To compare two runs, use `python -m runledger diff BEFORE_ID AFTER_ID --root PROJECT_DIR`. Add `--json` to inspect changed fields and paths or `--markdown` to export a report. Both formats include timing differences for completed records. Positive deltas mean the later run took longer. Missing measurements remain unavailable. Older records may lack provenance and are marked as unknown. Use `bundle diff` to compare portable packages.

A task included in the recorded plan but without an execution record is shown as `not_recorded`. This can happen when an earlier task failed or the run was interrupted. Added and removed refer to changes in the plan when both plans are available.

When both bundles use the current summary format, `bundle diff` also compares exit codes, failure categories, retry outcomes and recorded blocking links. Older bundles omit these comparisons because the evidence may be unavailable.

Local comparisons also show changed exit codes, failure categories, snapshot fields and retry outcomes. Attempt durations and console output are excluded from outcome comparisons. The dashboard displays the same changes.

## Watch source files

Run the selected workflow once and repeat affected tasks when declared source inputs change.

```sh
python -m runledger watch examples/inventory/workflow.json report --jobs 2
python -m runledger watch examples/inventory/workflow.json report --interval 0.5 --debounce 1 --json
```

The watcher polls file contents, permissions and symbolic link destinations, including files added or removed from input globs. Retargeting a link triggers a rerun even when both files have identical contents. Exclusions apply. Changes to the workflow file reload the definition and select all requested tasks. Generated outputs are ignored to prevent repeated runs. Declare source files as inputs for the watcher to notice them. The initial run starts immediately and later changes wait for the debounce period. Failed runs remain in the history and the watcher continues waiting for changes. Invalid edits to the workflow are reported and retried after the file changes again. Press Ctrl+C to stop.

The watcher accepts `--no-cache`, `--restore`, `--keep-going` and `--run-timeout SECONDS` with the same meanings as `run`. The time limit applies separately to each run. After a timeout, the watcher waits for another change.

When embedding the watcher, set its `stop` threading event to interrupt an active task and stop watching. The run is recorded as interrupted and can be resumed. The Python `run_workflow` API also accepts a `cancel_event` threading event.

`--json` emits one object per line with `schema_version` set to `1` and `watch_run_started`, `watch_run_finished` or `watch_error` as its `event`. Started events include changed `paths` and selected `targets`. Finished events include `run_id` and `status`. Errors include an `error` message. Obtain the JSON Schema with `python -m runledger schema --watch` and validate each line separately.

When no targets are specified, the initial started event lists all workflow tasks as targets. Explicit targets are listed as requested. Dependencies are resolved when the workflow runs.

After a watch error, the next valid snapshot retries the requested workflow, even if the manifest was restored to its original contents. The retry uses the normal cache settings. Its started event can have an empty `paths` list when no files differ from the last processed snapshot.

If the manifest is invalid when watching starts, the watcher reports the error and waits for a valid edit. An initially missing or unreadable manifest and an unknown requested target still produce an immediate command error.

## Check the impact of changes

To see which tasks might be affected by changed files, provide paths relative to the workflow directory.

```sh
python -m runledger impact examples/basic/workflow.json measurements.csv
python -m runledger impact examples/basic/workflow.json process.py build/summary.json --target report --json
python -m runledger impact examples/basic/workflow.json --git
python -m runledger impact examples/basic/workflow.json --base origin/main
```

The check follows declared dependencies and includes producers of changed outputs. Repeat `--target` to limit it to several final tasks. Paths unused by the selected workflow appear separately. The check runs no commands and creates no local state. It reports potential impact and does not check current file contents.

Git changes to unrelated symlinks pointing outside the project appear as unmatched paths. Explicit paths must still resolve inside the project.

If an input glob matches a file symlink, changes to its in-project target also select the task. This includes deleting the target while the link remains. Symlink directories are not traversed.

If the workflow JSON file changes, the check includes all selected tasks as a precaution. Review cache decisions during a run to see which tasks actually need to execute.

With `--git`, the check includes staged and unstaged changes and new, non-ignored files in the project. Renames include both the old and new paths. Runledger's local state is excluded. You can combine `--git` with explicit paths. This requires Git and an accessible repository.

With `--base REFERENCE`, the working tree is compared with a Git commit, branch or tag. The check includes committed changes since that reference and new, non-ignored files. Use a local reference such as `main` if `origin/main` is unavailable.

To execute affected tasks, use the same paths with `run --affected`, or select Git changes with `run --git` or `run --base REFERENCE`.

```sh
python -m runledger run examples/basic/workflow.json report --affected process.py --explain
python -m runledger run examples/basic/workflow.json --git --explain
```

You can repeat `--affected` and combine it with Git. Task names before the options limit analysis to those targets and their dependencies. Execution includes prerequisites of selected tasks, which may run if they lack a valid cached result. If no tasks are affected, the command exits without creating a run. The selection and its reasons are saved in history when the workflow runs.

To review the same selection without running commands or creating local state, use `preview`.

~~~sh
python -m runledger preview examples/basic/workflow.json report --affected process.py
python -m runledger preview examples/basic/workflow.json --base origin/main --json
~~~

The preview includes prerequisites. A task may be `deferred` if its result depends on a task that still needs to run.

In the dashboard, **Change impact** accepts paths or detects changes with Git. In the demo, try a path such as `measurements.csv`. In a configured project, you can also compare with a Git reference from the dashboard.

## Export reports and comparisons

To share a comparison, add `--markdown` or choose **Download comparison as Markdown** in the dashboard after comparing. The report includes changed paths and fields and omits command and environment values.

The dashboard comparison also shows wall-time and critical-path changes when available, plus duration changes for matching tasks. Positive values indicate a longer later run. Use `timing --baseline` for the full timing comparison in JSON.

```sh
python -m runledger diff BEFORE_ID AFTER_ID --root PROJECT_DIR --markdown > comparison.md
```

To export a run summary as Markdown, use

```sh
python -m runledger report ID --root PROJECT_DIR > report.md
python -m runledger report ID --root PROJECT_DIR --language en > report-en.md
python -m runledger report ID --root PROJECT_DIR --html --language en > report.html
python -m runledger report ID --root PROJECT_DIR --junit > junit.xml
python -m runledger diff BEFORE AFTER --root PROJECT_DIR --markdown --language en
python -m runledger bundle export ID run.zip --root PROJECT_DIR --language en
python -m runledger bundle diff before.zip after.zip --markdown --language en
```

Markdown defaults to English in the CLI. Use `--language es` for Spanish. Dashboard downloads use the selected language. The language option changes headings and labels while preserving recorded values and identifiers.

Add `--graph` to the Markdown report command to embed a Mermaid diagram of the recorded task outcomes and dependencies. For example, `python -m runledger report ID --root PROJECT_DIR --graph --language en` produces a diagram suitable for GitHub Markdown. The option cannot be combined with `--html` or `--junit`.

When task durations are complete, the Mermaid diagram outlines the measured critical path in gold. The GitHub Action's `include-graph` option and `bundle graph` use the same highlighting. Incomplete runs retain their status colors without a critical-path highlight.

JUnit XML represents each planned task as a test case. Failed tasks become failures, interrupted tasks become errors, and skipped tasks remain skipped. Reused results count as successful cases. The report includes task durations and the run ID, and excludes commands, environment values and console logs. Export after the run finishes. The export command succeeds when it writes a valid report, including for a failed workflow.

Use **Download HTML report** in the dashboard or `report --html` for a self-contained browser report with a dependency graph, task timings, a recorded timeline when available, and output fingerprints. The graph requires valid recorded dependencies and supports up to 200 tasks and 1,000 edges. It uses no external assets or scripts. The HTML report omits commands, environment values and console logs. Review task names and output paths before sharing.

Failed and interrupted HTML reports also include recorded causes and suggested checks. Verified bundles rendered with `bundle report --html` use the portable failure metadata when available.

When complete task durations are available, the graph highlights the measured dependency critical path in gold and lists its duration. Resource contention and worker limits can make wall time longer than this path.

The report includes statuses, cache decisions, dependencies, declared paths and saved fingerprints. It omits command arguments, environment variables and console output. Review paths before sharing the file. The report reflects the historical record. Use `verify ID` to check current files.

Records may contain sensitive information in local paths, arguments or command output. Avoid passing secrets as arguments.

## Exit codes and local state

The `plan`, `run`, `history` and `verify` commands accept `--json`. Verification returns 1 if a run is incomplete, lacks outputs, has changed files or lacks data needed for the requested check. A successful process returns 0, a task failure returns 1, and an invalid workflow or invocation returns 2.

JSON output is encoded as UTF-8 even when the terminal uses another encoding. Configure integrations to read it as UTF-8.

Only one run may be active per directory. An abrupt termination can leave `.runledger/lock`. Inspect it with `runledger unlock --root PROJECT_DIR`. If the owner is confirmed dead on the same host, use `runledger unlock --root PROJECT_DIR --apply` to remove the lock. Add `--json` for the status and reason.

Locks from older versions, other hosts, unreadable files and processes whose state cannot be determined are left in place. Host matching uses the machine hostname, so shared directories and containers with identical hostnames require manual investigation. Unlocking does not repair an interrupted record. Run `audit` afterward to inspect the ledger. If `unlock.lock` exists, `unlock` also reports its status and owner PID when available. An abandoned or legacy guard requires manual inspection before removal. Confirm that no unlock operation is active before removing it.

After confirming that any child processes have also stopped, preview recovery with `runledger recover ID --root PROJECT_DIR`. Add `--apply` to mark the abandoned run `interrupted` and complete its validated event history. The command refuses damaged journals and can be rerun if recovery was interrupted. Run `audit` afterward. Completed tasks remain available to `run --resume ID`. Recovery cannot determine the original stop time, so wall-time measurements and the timeline are unavailable for that run.

If a crash left an incomplete final JSON line, preview with `--discard-torn-tail`. The command still rejects damaged earlier lines and valid JSON events that fail validation. With `--apply`, it preserves the entire original journal as `events.pre-recovery.jsonl` in the run directory and records its SHA-256 in the run record. Keep the backup with the run. `audit` checks its presence and hash.

If the run record already has a final status but the process stopped before writing its final event, `recover` can seal the validated journal while preserving that status and its recorded finish time. The timeline is unavailable because its final event was reconstructed. A fully sealed run needs no recovery.

The lock starts with the process ID and run ID, followed by an ownership token. If a lock was replaced while a run was exiting, the previous owner leaves the replacement in place.

## Development

```sh
python -m tools.profile_tests --top 15
```

GitHub Actions runs tests on changes to main, pull requests and manual requests. The local test runner fails if no tests are discovered and reports the slowest tests.

To check the JSON schemas as well, install the optional dependencies with `python -m pip install -e '.[test]'`. The core works without them.

See the [roadmap](../ROADMAP.md) and [development guide](../DEVELOPMENT.md), currently in Spanish. Include tests with changes where appropriate.

[Guía de uso en español](usage.md)
