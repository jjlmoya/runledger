# Runledger use case catalog

<div align="center">
  <h3>See what runs, what gets reused, and what needs attention.</h3>
  <p>Pick a scenario below to see what Runledger does, what the result looks like, and how to try it.</p>
  <p><em>Real execution screenshots · Practical walkthroughs</em></p>
</div>

## Explore the scenarios

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>Run reports without repeating every step</strong><br>
      Reuse verified results when your data and commands still match.<br>
      <a href="#recurring-reports"><img src="screenshots/cache.jpg" alt="Dashboard showing four cached results and a 13 ms demo run" width="420"></a><br>
      <a href="#recurring-reports">Explore recurring reports →</a>
    </td>
    <td width="50%" valign="top">
      <strong>Keep inventory in sync as CSVs arrive</strong><br>
      Track new receipts and exclude drafts from the calculation.<br>
      <a href="#inventory-batches"><img src="screenshots/catalog-inventory.jpg" alt="Inventory dashboard showing reconcile and report tasks" width="420"></a><br>
      <a href="#inventory-batches">Explore inventory batches →</a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Build services side by side</strong><br>
      Run independent builds together and wait for both before deployment.<br>
      <a href="#monorepo-builds"><img src="screenshots/catalog-monorepo.jpg" alt="Monorepo dashboard showing API and worker tasks feeding deployment" width="420"></a><br>
      <a href="#monorepo-builds">Explore monorepo builds →</a>
    </td>
    <td width="50%" valign="top">
      <strong>Find the failure and pick up where you left off</strong><br>
      See which step blocked the workflow and resume verified work.<br>
      <a href="#failure-recovery"><img src="screenshots/diagnosis.jpg" alt="Failure diagnosis showing validate failed and publish skipped" width="420"></a><br>
      <a href="#failure-recovery">Explore failure recovery →</a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Know what a change will trigger</strong><br>
      Preview affected tasks and their dependencies before running them.<br>
      <a href="#change-impact"><img src="screenshots/affected-plan.jpg" alt="Affected task plan showing execution rounds and cache decisions" width="420"></a><br>
      <a href="#change-impact">Explore change impact →</a>
    </td>
    <td width="50%" valign="top">
      <strong>Catch slowdowns before they spread</strong><br>
      Compare fresh runs and flag tasks that exceed a timing budget.<br>
      <a href="#performance-budgets"><img src="screenshots/task-budget.jpg" alt="Run comparison showing a task exceeding its time budget" width="420"></a><br>
      <a href="#performance-budgets">Explore performance budgets →</a>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Check whether a past run still matches</strong><br>
      Verify current files and execution fingerprints without running commands.<br>
      <a href="#reproducibility-checks"><img src="screenshots/reproducibility.jpg" alt="Reproducibility check showing four matching task fingerprints" width="420"></a><br>
      <a href="#reproducibility-checks">Explore reproducibility checks →</a>
    </td>
    <td width="50%" valign="top">
      <strong>Share the full picture with your team</strong><br>
      Export a browser-ready report and a verifiable evidence bundle.<br>
      <a href="#portable-reports"><img src="screenshots/report.jpg" alt="Standalone HTML report with execution graph and task timeline" width="420"></a><br>
      <a href="#portable-reports">Explore portable reports →</a>
    </td>
  </tr>
</table>

## Try the examples

For incoming daily files, [combine recurring CSV exports](https://jjlmoya.github.io/runledger/use-cases/python-csv-directory-reports.html).
The downloadable starter shows a cached run and a rebuild after a new export arrives.

[![Actual execution report after a new CSV export arrived](screenshots/catalog-csv-exports.jpg)](https://jjlmoya.github.io/runledger/reports/csv-exports.html)

For a measured comparison of full and partial rebuilds, follow the [partitioned sales guide](https://jjlmoya.github.io/runledger/use-cases/partitioned-python-sales.html). It includes a downloadable starter and the timings recorded during the site build.

To keep run evidence in CI, follow the [GitHub Actions evidence guide](https://jjlmoya.github.io/runledger/use-cases/github-actions-workflow-evidence.html). It generates a workflow that uploads a verifiable bundle and JUnit results.

[![Actual local dashboard showing the cached CSV report tasks](screenshots/catalog-basic.jpg)](https://jjlmoya.github.io/runledger/reports/cached.html)

To connect scripts you already have, follow the [existing Python scripts guide](https://jjlmoya.github.io/runledger/use-cases/run-existing-python-scripts.html). Its downloadable starter creates a workflow with `init --script` and adds a dependent task with `task add`.

[![Actual cached report showing the run and publish tasks](screenshots/catalog-existing-scripts.jpg)](https://jjlmoya.github.io/runledger/reports/existing-scripts.html)

For a Python package with a `src/` layout, follow the [module workflow guide](https://jjlmoya.github.io/runledger/use-cases/run-python-package-modules.html). The starter connects two modules and tracks a relative import.

[![Actual cached execution report with the run and publish dependency graph](screenshots/catalog-module-report.jpg)](https://jjlmoya.github.io/runledger/reports/module-report.html)

For a Python project with third-party dependencies, the [release version checker](../examples/release-check/README.md) demonstrates installing a pinned requirements file in a generated GitHub Actions workflow.

Run the commands from the cloned repository with Python 3.11 or newer. On Windows, replace `python3` with `py -3`. Running examples creates local build files and a `.runledger` history in the example directory. Copy an example to a new directory before editing its files if you want to keep the checkout unchanged.

### Recurring reports

**Use it when** a daily or weekly report depends on a data file and a processing script. The basic example aggregates service latency measurements and writes a Markdown report.

```sh
python3 -m runledger run examples/basic/workflow.json report --explain --language en
python3 -m runledger run examples/basic/workflow.json report --explain --language en
```

The second run should show `cached` for both tasks. Change a measurement in `measurements.csv` in your copy and run again to regenerate the report.

[Workflow definition](../examples/basic/workflow.json)

[Explore the web guide and real cached report](https://jjlmoya.github.io/runledger/use-cases/python-csv-report-automation.html)

### Inventory batches

**Use it when** new files arrive in a folder and drafts should be ignored. This example reconciles warehouse receipts into stock totals, then writes a report.

```sh
python3 -m runledger run examples/inventory/workflow.json report --explain --language en
python3 -m runledger preview examples/inventory/workflow.json report
```

Add a receipt with `warehouse,sku,units` columns under `receipts/` in your copy. The next run includes it. Files under `receipts/drafts/` are excluded.

[Inventory walkthrough](../examples/inventory/README.md)

[Explore the web guide and real inventory report](https://jjlmoya.github.io/runledger/use-cases/python-inventory-csv.html)

### Monorepo builds

**Use it when** separate services can build independently but a final package needs both. The example builds an API and a worker from their own directories, then creates a deployment manifest.

```sh
python3 -m runledger plan examples/monorepo/workflow.json deploy --schedule --jobs 2
python3 -m runledger run examples/monorepo/workflow.json deploy --jobs 2 --explain --language en
```

The API and worker can run together. Deployment waits for both. Changing only the API configuration in your copy lets the worker remain cached.

[Monorepo walkthrough](../examples/monorepo/README.md)

### Failure recovery

**Use it when** a late validation fails after an expensive earlier step. The example intentionally rejects a sales total above its configured limit.

Copy `examples/failure-recovery` to a new directory named `recovery-demo`, then run

```sh
python3 -m runledger run recovery-demo/workflow.json --json
```

The command exits with 1. Copy the returned run ID into the commands below. Change `maximum_units` in `recovery-demo/rules.json` from 10 to 20 before resuming.

```sh
python3 -m runledger diagnose FAILED_ID --root recovery-demo --markdown --language en
python3 -m runledger run recovery-demo/workflow.json --resume FAILED_ID --explain --language en
```

The diagnosis identifies the failed validation and blocked publish step. Resume checks and reuses the successful collection step.

[Failure and recovery walkthrough](../examples/failure-recovery/README.md)

[Explore the web guide and failed run report](https://jjlmoya.github.io/runledger/use-cases/python-workflow-failure-recovery.html)

### Change impact

**Use it when** you want to see which tasks a changed file can affect before running them. This is useful locally and in CI when a repository contains several workflows.

```sh
python3 -m runledger impact examples/basic/workflow.json --git
python3 -m runledger preview examples/basic/workflow.json report --affected measurements.csv
python3 -m runledger run examples/basic/workflow.json report --affected measurements.csv --explain --language en
```

The first command reads Git changes. The next two explicitly select the sample CSV. Runledger follows dependencies and checks whether selected tasks can reuse results. Use `run --git` to execute tasks affected by actual Git changes.

[Change selection guide](usage.en.md#check-the-impact-of-changes)

### Performance budgets

**Use it when** a pipeline still produces correct results but has become slower. The timing example simulates a slower aggregation and compares fresh runs.

```sh
python3 -m runledger run examples/timing-budget/workflow.json --no-cache --json
```

Copy the example first if you plan to change it. Follow the walkthrough to increase the delay, record a second fresh run, and compare the IDs with `timing --baseline`. A task budget can make a CI check fail when the measured increase exceeds your limit.

[Timing budget walkthrough](../examples/timing-budget/README.md)

### Reproducibility checks

**Use it when** you need to know whether a saved result still matches the current workflow, files and environment. The check compares fingerprints without executing your commands.

```sh
python3 -m runledger run examples/basic/workflow.json report --language en
python3 -m runledger verify ID --root examples/basic --workflow examples/basic/workflow.json --json
```

Replace `ID` with the run ID from the first command. Change a measurement in a copy of the example and check again to see what changed.

### Portable reports

**Use it when** a teammate needs to inspect a run or its failure after the original machine is unavailable. Run a workflow, then replace `ID` with its returned run ID.

```sh
python3 -m runledger run examples/basic/workflow.json report --language en
python3 -m runledger report ID --root examples/basic --html --language en > report.html
python3 -m runledger bundle export ID run.zip --root examples/basic
python3 -m runledger bundle verify run.zip
```

Open `report.html` in a browser. The bundle contains recorded evidence and can be verified without extraction. Console logs and output artifacts are excluded by default. Review task names and file paths before sharing.

## Use your own commands

Start with `python3 -m runledger init my-project --language en`, then inspect `my-project/workflow.json`. Replace the sample commands and declare their inputs, outputs and dependencies. See the [command and workflow guide](usage.en.md) for options.

[Back to the README](../README.md)
