<div align="center">
  <h1>Runledger</h1>
  <h3>Local Python workflows with caching and a visual run history.</h3>
  <p>Connect scripts for CSV reports, builds and data processing. Reuse verified results, resume failed steps, and inspect every run in the dashboard.</p>
  <p>
    <a href="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml"><img src="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml/badge.svg?branch=main" alt="Test status"></a>
    &nbsp; <code>Python 3.11+</code> &nbsp; <code>CLI + local dashboard</code> &nbsp; <a href="LICENSE">MIT license</a>
  </p>
  <p><strong><a href="https://codespaces.new/jjlmoya/runledger">Open interactive demo in GitHub Codespaces →</a></strong></p>
  <p><a href="https://jjlmoya.github.io/runledger/impact-demo.html">Explore what reruns</a> &nbsp;·&nbsp; <a href="https://jjlmoya.github.io/runledger/replay.html">Replay a workflow</a> &nbsp;·&nbsp; <a href="https://jjlmoya.github.io/runledger/">Explore web reports</a> &nbsp;·&nbsp; <a href="#install">Install</a> &nbsp;·&nbsp; <a href="#try-it-in-a-minute">Try the demo</a> &nbsp;·&nbsp; <a href="docs/use-cases.md">Use cases</a> &nbsp;·&nbsp; <a href="docs/usage.en.md">Command reference</a></p>
</div>

[![Runledger connects local Python scripts, reuses verified results and shows a real workflow dashboard](docs/visuals/social-preview.png)](https://jjlmoya.github.io/runledger/)

[![Three real runs showing both tasks executed first, reused on the second run, and executed again after a CSV edit](docs/visuals/cache-journey.svg)](https://jjlmoya.github.io/runledger/impact-demo.html)

*Run the report once, reuse its verified results, then edit the CSV to rebuild. [Explore the interactive demo →](https://jjlmoya.github.io/runledger/impact-demo.html)*

![Runledger dashboard showing a four-task workflow, task states, a selected task's output, and execution history](docs/screenshots/overview.jpg)

*See what ran, where each step landed, and which files it produced in one view.*

## Try the dashboard in your browser

[Open in GitHub Codespaces](https://codespaces.new/jjlmoya/runledger) to launch a ready-to-run example. The dashboard opens on port 8765 with a recorded report. Select **Run workflow** to see cached tasks, then select **Ignore cache** and run again to compare a fresh execution.

Codespaces requires a GitHub account and may incur usage charges. Keep the forwarded port private because the dashboard can execute the configured workflow. For a no-account preview, [replay a recorded workflow](https://jjlmoya.github.io/runledger/replay.html).

## Install

Download the wheel from the [latest GitHub release](https://github.com/jjlmoya/runledger/releases/latest), or install v0.8.31 directly into an active Python 3.11+ virtual environment.

```sh
python -m pip install --use-feature=truststore https://github.com/jjlmoya/runledger/releases/download/v0.8.31/runledger-0.8.31-py3-none-any.whl
runledger dashboard
```

The release includes SHA-256 checksums and a source archive. See the [verification guide](docs/release-candidates.md#verify-and-install) for checking downloaded files. The PyPI project named `runledger` is a different project.

For virtual environment commands on macOS, Linux and Windows, follow the [visual first-run guide](https://jjlmoya.github.io/runledger/get-started.html). It also covers certificate errors.
If setup fails, [report a first-run problem](https://github.com/jjlmoya/runledger/issues/new?template=first-run.md). To suggest a practical example, [open a workflow request](https://github.com/jjlmoya/runledger/issues/new?template=use-case.md). Remove private data from public reports.

Prefer a visual setup? Use the [Python workflow builder](https://jjlmoya.github.io/runledger/workflow-builder.html) to connect scripts, download a workflow.json locally and copy the commands for your selected final task.

**Ready to use your own files?** Follow the [five-minute quickstart](docs/quickstart.md) to create a project, see a cache hit, and inspect its run history. No checkout is needed after installation.

Preview any initialization before creating files. For an existing script

```sh
runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --dry-run --language en
```

The preview lists planned files and shows the workflow definition. Add
`--json` for machine-readable output, then remove `--dry-run` to create it.

## What does Runledger solve?

When a report depends on several scripts, one small correction can mean rerunning the whole pipeline and manually tracking down stale results. Runledger lets you define tasks, their dependencies, and the files they use, then run the workflow with a single command.

On each run, it checks the declared inputs and outputs. For cache-enabled tasks, it reuses the verified result when the command, environment, and files still match. When something changes, it reruns the affected tasks and keeps a record of the decision.

**The payoff:** less waiting, fewer manual steps, and a clear trail when something fails.

**Wonder whether it fits your project?** Explore the [visual use case gallery](docs/use-cases.md) for real dashboard screenshots, practical examples, and commands you can try.

Start with the [Python CSV report guide](https://jjlmoya.github.io/runledger/use-cases/python-csv-report-automation.html) to see a fresh run, a cached run and the workflow definition side by side.

**Already have a CSV?** Inspect its columns locally, then create a report workflow using your own column names.

```sh
runledger csv inspect measurements.csv
runledger csv preview measurements.csv --group-by service --sum-column latency_ms
runledger init . --csv measurements.csv --group-by service --sum-column latency_ms --language en
runledger run workflow.json report --explain --language en
```

The inspection samples up to 100 rows and shows column names and observed types without printing row values. Use `--rows 1000` for a larger sample or `--json` for machine-readable output. Numeric observations can include identifiers, so choose the column to sum deliberately.

The preview reads the full CSV and prints the same Markdown report the workflow
will generate, without creating files. Use `--json` for the summary, omit
`--sum-column` for counts alone, or add `--delimiter auto` for detection.
The report includes the selected group values.

For exports with an unknown separator, try automatic detection in both steps

```sh
runledger csv inspect measurements.csv --delimiter auto
runledger init . --csv measurements.csv --delimiter auto --group-by service --sum-column latency_ms --language en
```

Detection checks up to 100 rows per file and requires a unique separator.
For ambiguous files, specify `comma`, `semicolon`, `tab` or `pipe` explicitly.
Initialization records the detected separator in the workflow. For example

```sh
runledger csv inspect measurements.csv --delimiter semicolon
runledger init . --csv measurements.csv --delimiter semicolon --group-by service --sum-column latency_ms --language en
```

The default is `comma`.

The report contains row counts and sums in `build/report.md`. Omit `--sum-column` for counts alone. Editing the CSV rebuilds the affected tasks. The initializer preserves existing files and requires a folder without `workflow.json` or `csv_report.py`.

For recurring exports, use `--csv-directory exports` in place of
`--csv measurements.csv`. The report includes each direct `*.csv` file in
that folder and rebuilds when files are added or removed.
For nested exports, use `--csv-glob "exports/**/*.csv" --exclude-glob "exports/**/drafts/**"`.
See the [CSV exports walkthrough](https://jjlmoya.github.io/runledger/use-cases/python-csv-directory-reports.html) for a downloadable example and real run reports.

[![Real execution report for incoming CSV exports](docs/screenshots/catalog-csv-exports.jpg)](https://jjlmoya.github.io/runledger/use-cases/python-csv-directory-reports.html)

Try [inventory reconciliation](https://jjlmoya.github.io/runledger/use-cases/python-inventory-csv.html) with `runledger init inventory-demo --template inventory --language en`. Add a receipt and see the report rebuild while drafts stay excluded.

For a larger workload, see the [measured regional sales example](https://jjlmoya.github.io/runledger/use-cases/partitioned-python-sales.html). It compares a full rerun with rebuilding one changed region and checks that both produce the same report.

Already have scripts? [Connect existing Python scripts](https://jjlmoya.github.io/runledger/use-cases/run-existing-python-scripts.html) with a downloadable example that generates the workflow and adds a dependent task.

Using a Python package? [Run modules from a src layout](https://jjlmoya.github.io/runledger/use-cases/run-python-package-modules.html) and see how a changed relative import rebuilds the report.

## See the workflow before running it

Export dependencies as a Mermaid diagram that renders directly in GitHub Markdown. This example comes from the included [monorepo workflow](examples/monorepo/workflow.json).

```mermaid
flowchart LR
  n0["api"]
  n1["worker"]
  n2["deploy"]
  n0 --> n2
  n1 --> n2
```

~~~sh
python3 -m runledger plan examples/monorepo/workflow.json --mermaid
~~~

The export includes task and resource names and leaves out commands and environment values.

## Try it in a minute

You need Python 3.11 or newer and Git. The demo uses the standard library and runs directly from the checkout.

Check your interpreter with `python3 --version` on macOS or Linux, or `py -3 --version` on Windows. If it is older than 3.11, use an installed newer interpreter in the commands below, such as `python3.11` or `py -3.11`.

On macOS or Linux:

~~~sh
git clone https://github.com/jjlmoya/runledger.git
cd runledger
python3 -m runledger dashboard
~~~

On Windows PowerShell:

~~~powershell
git clone https://github.com/jjlmoya/runledger.git
cd runledger
py -3 -m runledger dashboard
~~~

The demo opens in your browser with sample data. The dashboard opens in English. Use the language selector to switch to Spanish. Select **Run workflow** to watch the workflow run. Toggle **Ignore cache** to compare a full run with one that reuses results. Press Ctrl+C to close the dashboard and remove the temporary demo files.

Ready to use your own files? [Create a starter project](#create-a-project-and-check-the-cache) and run it twice to see the cache in action.
The generated workflow links to the JSON Schema for editor suggestions and validation.

<details>
<summary>Install the runledger command</summary>

On macOS or Linux:

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
runledger --version
~~~

On Windows PowerShell:

~~~powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
runledger --version
~~~

Run these commands from the cloned repository to use `runledger` anywhere in the activated environment. Installation may download Python build dependencies. Without installation, use `python3 -m runledger` from the checkout, or `py -3 -m runledger` on Windows.

</details>

## Why use it?

- **Skip work that is already done.** The cache avoids rerunning tasks whose inputs and outputs are still valid.
- **Find problems quickly.** The dashboard shows dependencies, status, duration, output files, and retry attempts.
- **Trace a failure to its cause.** Choose **Diagnose failures** in the dashboard or run `runledger diagnose ID` to see which tasks failed and which were blocked by them.
- **Pick up where you left off.** Inspect stdout and stderr in the dashboard or terminal, resume verified tasks, and restore saved artifacts.
- **Stop a running workflow safely.** Request cancellation from another terminal and resume completed tasks later.
- **Understand each decision.** Compare runs, verify current files, audit history, and export Markdown reports.
- **Share a visual report.** Download a self-contained HTML report with task timings, a timeline and output fingerprints.
- **Check reproducibility before rerunning.** Verify the current workflow, environment and files against a saved run without executing commands.
- **Find the slowest dependency chain.** The dashboard highlights the critical path and shows its measured duration.
- **See the impact of a change.** Use `impact --git` to see which tasks depend on local changes, or `run --git` to execute the affected tasks.
- **Keep a workflow running during development.** Use `watch` to rerun affected tasks when declared source files change.
- **Keep independent work moving.** With `--keep-going`, branches that do not depend on a failed task can finish.
- **Run workflows in GitHub Actions.** Generate a CI file with `runledger ci init workflow.json --target report --evidence`. The [visual guide](https://jjlmoya.github.io/runledger/use-cases/github-actions-workflow-evidence.html) shows how to download a run bundle and JUnit results. The [action reference](docs/usage.en.md#github-actions) covers the job summary and other options.
- **Catch slower workflows in CI.** Set a wall-time budget against a recorded baseline to flag regressions in the GitHub Actions step.

<details>
<summary>Preview the workflow readiness check</summary>

Check local executables, environment variables, files and working directories before running tasks. The panel suggests fixes when prerequisites are missing.

![Runledger workflow readiness panel showing four tasks ready](docs/screenshots/readiness.jpg)

</details>

## Find the failure and pick up where you left off

A failed validation can block the report that depends on it. Select **Diagnose failures** to see the failed task and the tasks it blocked. Inspect the task's stderr, fix the input, then use `run --resume ID` to reuse verified work.

![Runledger history showing a failed validation and the publish task skipped because of it](docs/screenshots/diagnosis.jpg)

The [failure and recovery example](examples/failure-recovery/README.md) walks through a real failed run, a rule change and a successful resume.

With Runledger installed, create this example anywhere with `runledger init recovery-demo --template failure-recovery --language en`. Open `recovery-demo/README.md` for the walkthrough.

## See the difference on the next run

In this demo, a fresh pass ran four tasks in 605 ms. A cached pass verified and reused all four results in 13 ms.

![Runledger dashboard after all four task results were reused from cache](docs/screenshots/cache.jpg)

*Local demo: 4 results reused in 13 ms. Savings depend on how long your own commands take.*

## Preview the work before running it

In **Change impact**, enter a path such as `measurements.csv`, choose **Check impact**, then **Preview affected plan**. Runledger shows the tasks and prerequisites, expected cache decisions, and possible execution rounds. Choose **Run affected tasks** when the selection looks right. The run records the paths and tasks in history.

![Affected task plan showing three possible rounds and four cached task decisions](docs/screenshots/affected-plan.jpg)

*The demo shows a cached plan. Choose **Ignore cache** to preview a fresh run.*

Choose a **Baseline run** in the plan preview and select **Explain plan changes** to see which fingerprints and input paths changed since that run.

![Plan explanation showing changed fingerprints and input paths against a recorded baseline](docs/screenshots/plan-explanation.jpg)

## Check whether a run is still reproducible

Select a run and click **Check reproducibility**. Runledger compares the current workflow, inputs, executables and environment with the saved run. The panel shows which tasks still match and which need attention. Open **File details** to inspect individual inputs and outputs. The check runs without executing your commands.

![Runledger history showing four verified task cards and expandable file details](docs/screenshots/reproducibility.jpg)

From the terminal, use `runledger verify ID --root PROJECT_DIR --workflow PROJECT_DIR/workflow.json` for the same check. External services can still change independently of the recorded environment.

## See tasks overlap

Open **Task timeline** to see when tasks ran together, how much time the workflow was busy, and its peak concurrency. Select a task in the timeline to inspect its details.

![Task timeline showing overlapping aggregate and quality checks in a real demo run](docs/screenshots/timeline.jpg)

## Estimate a future run

Choose a successful fresh run and select a worker count under **Estimate schedule**. Runledger uses its recorded task durations to simulate dependencies and exclusive resources. See which tasks could overlap before changing your worker count.

![Schedule estimate showing predicted task intervals and worker count](docs/screenshots/estimate.jpg)

The estimate depends on past measurements. Actual times can change with machine load and inputs.

Use **Compare 1–16 workers** to see where additional workers stop saving time.

<details>
<summary>View the worker comparison</summary>

![Worker comparison showing estimated durations, speedup and savings](docs/screenshots/scaling.jpg)

</details>

## Share a report anyone can open

Download an HTML report from the history panel to share the execution graph, measured critical path, task timings, output fingerprints and the recorded timeline. The file opens in a browser and works offline. Commands, environment values and console logs are excluded.

For CI test dashboards, export task outcomes with `runledger report ID --root PROJECT_DIR --junit > junit.xml`.

![Standalone Runledger HTML report with the critical path highlighted in gold and a task timeline](docs/screenshots/report.jpg)

## Track performance over time

Load **Historical timings** in the dashboard to see median and p95 durations for the whole workflow, its critical path, and individual tasks. Runledger keeps cached and fresh runs in separate groups so you can compare like with like.

![Historical timings panel showing fresh and cached groups, wall time, critical path and task percentiles](docs/screenshots/timings.jpg)

*Demo measurements from two fresh runs and one cached run. Larger samples make percentiles more informative.*

## Catch a slow task before it hides in the total

Compare two runs and set a maximum duration increase per task. The dashboard highlights tasks over the limit, and the same check can fail a GitHub Actions step. Runledger checks the workflow filename, task dependencies and execution conditions before evaluating the budget.

![Runledger comparing two fresh runs and highlighting a task over the selected timing budget](docs/screenshots/task-budget.jpg)

*In the [timing example](examples/timing-budget/README.md), a simulated slowdown adds about 745 ms to `summarize`. The 0.3-second budget catches it while the sales report stays unchanged.*

~~~sh
runledger timing AFTER_ID --baseline BEFORE_ID --root PROJECT_DIR --max-task-regression 0.5 --json
~~~

Keep an important baseline through history cleanup with `runledger pin BEFORE_ID --root PROJECT_DIR --note "Release baseline"`. Find it under **Pinned only** in the dashboard or list pins with `runledger pins --root PROJECT_DIR`. Remove one with `runledger unpin BEFORE_ID --root PROJECT_DIR`.

For subsequent checks, `runledger timing AFTER_ID --baseline-pinned --root PROJECT_DIR --max-task-regression 0.5` automatically selects the latest earlier comparable pin. The check exits with 2 if none is available.

For a less noisy reference, use `--baseline-history 10 --min-samples 5` to compare against the median of up to ten earlier comparable runs. The JSON lists the sample IDs used for the budget.

<details>
<summary>See a pinned release baseline</summary>

![Dashboard history filtered to a pinned run with its Release baseline note](docs/screenshots/pins.jpg)

</details>

## Create a project and check the cache

To create a portable starter project, run this from the cloned repository. On Windows, replace `python3` with `py -3`.

~~~sh
python3 -m runledger init my-project --language en
python3 -m runledger run my-project/workflow.json report --explain --language en
python3 -m runledger run my-project/workflow.json report --explain --language en
~~~

The starter includes a sample CSV, two dependent tasks, and a Git ignore file. Edit `my-project/sales.csv` and run again to see the cache respond to changes. The `--language en` option prints the run summary in English. Existing starter files are never overwritten, and an existing `.gitignore` is preserved.

On the second run, both tasks reuse their verified results. The run ID above these lines will be different each time.

~~~text
  summarize: cached
    Cache: Reused verified result
  report: cached
    Cache: Reused verified result
~~~

Change the CSV and run again to see the affected tasks execute. Every run keeps its own record, including the reason a cached result was reused or rejected.

For scripts and integrations, add `--events` to the `run` command to receive live, versioned JSON Lines as tasks start and finish.

To retrieve the saved events and share a portable evidence package, replace `ID` below with the run ID printed above. These commands work from the cloned repository.

~~~sh
python3 -m runledger events ID --root my-project
python3 -m runledger bundle export ID run.zip --root my-project
python3 -m runledger bundle verify run.zip
python3 -m runledger bundle inspect run.zip
~~~

Use `bundle report run.zip` to read the Markdown report or `bundle diff before.zip after.zip` to compare two packages. Console logs are excluded by default. On Windows, replace `python3` with `py -3`.

From the checkout, run the same workflow twice. On Windows, replace `python3` with `py -3`.

~~~sh
# First pass: generate and save the results.
python3 -m runledger run examples/basic/workflow.json report --explain --language en

# Second pass: reuse results that still match.
python3 -m runledger run examples/basic/workflow.json report --explain --language en

# Inspect the saved runs.
python3 -m runledger history --root examples/basic
~~~

## Connect your own commands

Already have a Python script? From your project directory, generate a workflow without changing your existing files

~~~sh
runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --language en
runledger run workflow.json --explain --language en
~~~

For a package entry point, use `runledger init . --module sales.report --output build/report.md`. The same option works with `task add`. The initializer creates `workflow.json` only if it does not exist. Repeat `--input` and `--output` for additional files. Use `--input-glob 'data/**/*.csv'` for arriving files, `--exclude-glob 'data/drafts/**'` to skip drafts and `--pass-env API_TOKEN` to inherit a required variable. Review the workflow before running it. See the [quickstart](docs/quickstart.md#use-an-existing-python-script) for arguments and caching details.

Add another script with `runledger task add workflow.json publish --script scripts/publish.py --input build/report.md --output build/published.md --depends-on run`. Append `--dry-run` to preview the validated task definition without changing the workflow. To rename a task and update its dependency references, use `runledger task rename workflow.json run collect --dry-run`, then repeat without `--dry-run`.

Change an existing task with `runledger task update workflow.json publish --set 'timeout=60' --dry-run`. Remove `--dry-run` to save the validated update. See [task updates](docs/usage.en.md#update-an-existing-task) for list edits and other fields.

Define what each task runs, which files it needs, and what it produces. Dependencies determine the execution order. Run `doctor workflow.json` to check local prerequisites before launching tasks. Use `plan --schedule --jobs 2` with a workflow path to preview compatible parallel groups.

The `{python}` executable uses the interpreter running Runledger.

~~~json
{
  "tasks": {
    "summary": {
      "argv": ["{python}", "process.py", "summarize"],
      "inputs": ["process.py", "measurements.csv"],
      "outputs": ["build/summary.json"],
      "cache": true
    },
    "report": {
      "argv": ["{python}", "process.py", "report"],
      "depends_on": ["summary"],
      "inputs": ["process.py", "build/summary.json"],
      "outputs": ["build/report.md"],
      "cache": true
    }
  }
}
~~~

~~~sh
python3 -m runledger run workflow.json report --language en
python3 -m runledger dashboard --root .
~~~

To run your own trusted workflow from the dashboard, opt in explicitly.

~~~sh
python3 -m runledger dashboard --root . --workflow workflow.json --allow-run
~~~

The dashboard then runs the configured workflow with one worker. Choose a **Target task** to run just that task and its dependencies, or leave **All tasks** selected. **Ignore cache** forces a fresh run. While it runs, the dashboard refreshes the history automatically. Choose **Cancel run** to stop it and keep the recorded results. The workflow is reloaded before each run, so edits take effect immediately. Its commands execute locally with your permissions. Without `--allow-run`, the project dashboard stays read-only.

Choose **Preview plan** to see which tasks would run, reuse cached results, or wait on dependencies. Previewing checks local files and cache without executing tasks, including in read-only project mode.

Select a failed or interrupted run to **Preview resume** or **Resume selected run**. Runledger checks the current fingerprints and outputs before reusing completed tasks.

Set **Workers** to run independent tasks in parallel. **Preview plan** also shows possible rounds that respect dependencies and exclusive resources.

For incremental work, use **Change impact** to inspect file or Git changes, then choose **Run affected tasks**. The selection is recorded in history and checked again before execution.

Choose **Preview affected plan** to inspect cache decisions and resource-aware rounds for that selection before running.

Runledger fits data pipelines, recurring reports, builds, and multi-step experiments. Commands run on your machine, and history and cache stay in the project directory.

## Explore further

- [Visual use case gallery](docs/use-cases.md) — reports, inventory, builds, recovery, CI and performance
- [Release candidates](docs/release-candidates.md) — build, verify and install GitHub Actions artifacts
- [Distribution reports](docs/distribution.md) — compare public GitHub signals over time
- [Command and options guide](docs/usage.en.md) · [Spanish version](docs/usage.md)
- [Changelog](CHANGELOG.md)
- [Contributing guide](CONTRIBUTING.md)
- Compare the current workflow with a saved run using `runledger explain WORKFLOW --against ID`.
- [Ready-to-run example workflow](examples/basic/workflow.json)
- [Inventory batches example](examples/inventory/README.md) — track new CSV files and exclude drafts
- [Monorepo deployment example](examples/monorepo/README.md) — build services from separate working directories
- [JSON schema](runledger/workflow.schema.json)
- [Lifecycle event schema](runledger/events.schema.json)
- [Roadmap](ROADMAP.md) — Spanish
- [Development guide](DEVELOPMENT.md) — Spanish

Runledger is open source under the [MIT license](LICENSE).
