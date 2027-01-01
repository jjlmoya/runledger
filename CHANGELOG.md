# Changelog

Changes to Runledger are recorded here.

## 0.8.31 — 2027-01-01

### Clearer CLI diagnostics

- Translate available workflow diagnostics for commands including doctor, preview and plan.
- Explain unknown run IDs and lock conflicts in English by default.
- Preserve Spanish messages when `--language es` is selected.

## 0.8.30 — 2027-01-01

### English CLI defaults

- Default CLI summaries, diagnostics and Markdown exports to English.
- Use `--language es` to retain Spanish output in scripts and integrations.
- JSON codes and recorded workflow data remain unchanged.

## 0.8.29 — 2027-01-01

### Preview a CSV report

- Add `csv preview` to print the complete Markdown report without creating files.
- Support JSON summaries, optional sums and automatic separator detection.
- Use the same aggregation and rendering as the generated workflow.

## 0.8.28 — 2027-01-01

### Detect CSV separators during setup

- Add `--delimiter auto` to CSV inspection and report initialization.
- Check bounded samples of each file and reject ambiguous or mixed separators.
- Save the detected separator in the generated workflow for repeatable runs.

## 0.8.27 — 2027-01-01

### Package discovery and CSV walkthrough

- Add descriptive package keywords, classifiers and links to the guides and issue tracker.
- Verify discovery metadata in both distribution formats.
- Fix and execute the README CSV walkthrough in a documentation test.

## 0.8.26 — 2027-01-01

### Preview project initialization

- Use `init --dry-run` to validate all initialization modes without writing files.
- Review planned files and the workflow definition in text or with `--json`.
- Check the installed preview and document it for existing Python scripts.

## 0.8.25 — 2027-01-01

### CSV field separators

- Select comma, semicolon, tab or pipe for CSV inspection and report initialization.
- Preserve the selected separator in generated workflows for files, directories and globs.
- Suggest alternative separators when a single header contains one.

## 0.8.24 — 2027-01-01

### Inspect CSV columns before creating a report

- Add `runledger csv inspect FILE` to sample column types and counts without exposing row values.
- Support bounded samples and JSON output. Verify the guide with the installed wheel.

## 0.8.23 — 2027-01-01

### Nested CSV report inputs

- Create reports with repeated `init --csv-glob` patterns and optional `--exclude-glob` rules.
- Track nested files with the same matching rules used by workflow caching.
- Verify the nested export guide with the installed package.

## 0.8.22 — 2027-01-01

### Reports from incoming CSV files

- Create a report with `init --csv-directory` to combine direct CSV children.
- Rebuild when files are added or removed. Validate selected columns in every file.
- Verify the directory example with the installed package and the public guide.

## 0.8.21 — 2027-01-01

### Reports from existing CSV files

- Create a workflow from an existing CSV with `init --csv` and `--group-by`.
- Optionally sum a numeric column with `--sum-column`. The report rebuilds when the CSV changes.
- Verify the CSV guide against the installed package on Linux, Windows and macOS.

## 0.8.20 — 2027-01-01

### Inventory starter

- Create a runnable inventory project with \`init --template inventory\`.
- Track incoming receipt CSVs, exclude drafts and rebuild the report when receipts change.

## 0.8.19 — 2027-01-01

### Update existing tasks

- Edit inputs, outputs, dependencies and task fields from the CLI.
- Preview validated changes without writing and redact environment values in summaries.

## 0.8.18 — 2027-01-01

### Safer artifact restoration

- Detect destination changes while staging and publishing restored outputs.
- Roll back earlier replacements when a later destination changes, preserving conflicting files and backups.

## 0.8.17 — 2027-01-01

### Watch symbolic links

- Rerun affected tasks when an input link changes destination, including when both targets have identical content.
- Track links in parent directories and globbed inputs using the same fingerprints as the cache.

## 0.8.16

### GitHub Actions release pin

- Generate workflows using the verified v0.8.15 action commit.
- Add `ci init --action-ref` to select a different action repository and full commit SHA.
- Verify the default pin against its published release in CI.

## 0.8.15 — 2027-01-01

### GitHub Actions evidence

- Add `ci init --evidence` to upload the run bundle and JUnit results, including after failed tasks when evidence is available.
- Add a visual CI walkthrough and verify artifact transfer in GitHub Actions.

## 0.8.14 — 2027-01-01

### Preview task additions

- Add `task add --dry-run` to validate and display a script or module task without modifying the workflow.
- Support JSON previews and read-only workflow files.

## 0.8.13 — 2027-01-01

### Python module scaffolding

- Add `--module` to `init` and `task add` for local module and package entry points.
- Configure `PYTHONPATH=src` for unambiguous src layouts and reject conflicting environment options.

## 0.8.12 — 2027-01-01

### Python module entry points

- Track package initializers and relative imports for matching `python -m` tasks.
- Include the task working directory in module lookup for caching, verification and watch.

## 0.8.11 — 2026-12-31

### Workflow task renaming

- Add `task rename` with a read-only preview and automatic updates to direct dependencies.
- Validate the edited workflow before saving and preserve existing run history.

## 0.8.10 — 2026-12-31

### Workflow task removal

- Add `task remove` with a read-only preview and optional removal of dependent task definitions.
- Validate and atomically update the workflow while preserving scripts, outputs and history.

## 0.8.9 — 2026-12-31

### Required input verification

- Report missing required patterns as changed fingerprints and propagate the change to dependent tasks.
- Show unmatched patterns and previously tracked paths in verification, final-run diagnostics and the dashboard.

## 0.8.8 — 2026-12-31

### Required input patterns

- Add `require_input_globs` to block tasks when any input pattern has no files after exclusions.
- Surface missing patterns in `doctor`, previews, failure diagnosis and the dashboard.
- Add `--require-input-globs` to script scaffolding and demonstrate it in the inventory example.

## 0.8.7 — 2026-12-31

### Input pattern warnings

- Warn in `doctor` and the dashboard when an input glob matches no files after exclusions.
- Keep empty patterns nonblocking and account for files generated by dependencies.

## 0.8.6 — 2026-12-31

### Interactive browser demo

- Add a GitHub Codespaces environment with a seeded example dashboard and a direct launch link.
- Permit a single explicitly configured HTTPS origin for trusted dashboard forwarding.
- Test forwarded requests and cache reuse in the example environment.

## 0.8.5 — 2026-12-31

### Local dashboard startup

- Avoid reverse DNS lookups when binding the local dashboard server.
- Improve first-run CI diagnostics when the dashboard fails to start.

## 0.8.4 — 2026-12-31

### Local Python imports

- Track statically imported project Python files for scripts created with `init --script` and `task add`.
- Check imported files during cache reuse, verification, impact analysis and watching.
- Isolate Python bytecode caches for tracked scripts to avoid stale bytecode after rapid edits.
- Add `--no-python-imports` for projects that declare all inputs manually.

## 0.8.3 — 2026-12-31

### Python versions in GitHub Actions

- Add a `python-version` input to the action and use it to install Runledger and run tasks.
- Generate workflows with `ci init --python-version` so dependency installation and task execution use the same interpreter.

## 0.8.2 — 2026-12-31

### GitHub Actions onboarding

- Pin generated workflows to the verified v0.8.1 action runtime, including input symlink tracking.
- Check the generated release-check example against the committed workflow and exercise the pinned action in CI.

## 0.8.1 — 2026-12-31

### Input symlink reliability

- Invalidate cached results when an input symlink or its resolved destination changes, even when file contents are identical.
- Check link fingerprints during input verification and detect changes while a task runs.
- Mark older records with inputs but no link fingerprints as unverifiable when checking inputs.

## 0.8.0 — 2026-12-31

### GitHub Actions dependencies

- Add `ci init --requirements` to install a repository-relative Python requirements file before running the action.
- Include a runnable release-version checking example with a pinned third-party dependency.

## 0.7.0 — 2026-12-31

### GitHub Actions setup

- Generate a GitHub Actions workflow for an existing project with `ci init`, including target and concurrency options.
- Validate the workflow, preserve existing CI files and report required environment variable names for configuration.

## 0.6.0 — 2026-12-31

### GitHub Actions

- Expose the composite action at the repository root for `uses: jjlmoya/runledger@v0.6.0`.
- Keep the previous subdirectory action available and check both definitions for drift.

## 0.5.0 — 2026-12-31

### Existing workflows

- Declare dynamic input globs, exclusions and required environment variables with `init --script` and `task add`.
- Validate these options before writing the workflow and track changes through the existing cache rules.

## 0.4.0 — 2026-12-31

### Existing workflows

- Add script tasks to an existing workflow with `task add`, including inputs, outputs, arguments and dependencies.
- Validate the complete workflow before replacing the file and reject detected concurrent edits.

## 0.3.0 — 2026-12-31

### Existing projects

- Create a workflow for an existing Python script with `init --script`, declared inputs, outputs and arguments.
- Protect existing workflow files and enable caching when outputs are declared.

## 0.2.0 — 2026-12-31

### Starter projects

- Add `init --template failure-recovery` to create the runnable failure and resume example from an installed package.
- Verify the template in built wheels and exercise failure recovery during installation checks.

## 0.1.0 — 2026-12-31

### Distribution

- Add a manual GitHub Actions release candidate workflow with verified wheel and source archives, checksums and installation checks.

### Fixes

- Reject task environment names that collide on Windows before launching a command.
- Order run history by timestamp instant across time zones, including legacy records without a time zone.
- Select tasks with globbed file symlinks when their in-project targets change or are deleted.
- Consume bounded dashboard POST bodies before rejecting requests to avoid connection resets on Windows.

### Workflow execution

- Use the running Python interpreter in all bundled example workflows.
- Support `"{python}"` as the executable for the current Python interpreter. New starter projects use it without requiring `python` on PATH.
- Print project creation summaries in English with `init --language en`.
- Print human-readable run summaries in English with `run --language en`.
- Recheck task fingerprints before recording success when later tasks may have changed earlier inputs.
- Recheck completed outputs before recording success and report any changed paths.
- Interrupt runs when the workflow file changes and retain the reason in reports and portable evidence.
- Compare a dashboard plan with a recorded run and show changed fingerprint fields and input paths.
- Explain predicted downstream reuse after artifact restoration with `explain --restore`.
- Recognize dependency-generated executables and working directories in `doctor`.
- Predict downstream cache hits after verified artifact restoration without modifying the project.
- Preview cache decisions and resource schedules for a checked change selection before running it.
- Run tasks affected by file or Git changes from the dashboard, rechecking and recording the selection.
- Configure dashboard worker counts and preview resource-aware rounds before running or resuming.
- Preview and resume failed or interrupted dashboard runs using verified outputs and the original targets.
- Preview target dependencies and expected cache decisions in the dashboard without executing tasks.
- Select a target task in the dashboard to run only its dependencies and the task itself.
- Opt in to running a trusted project workflow from the local dashboard with `--allow-run`.
- Watch dashboard-started runs update and cancel them while preserving their history.
- Run dependency graphs with configurable workers, exclusive resources, retries and time limits.
- Interrupt active workflows from a Python cancellation event or stop an active watcher.
- Configure cache restoration, independent task continuation and per-run time limits in `watch`.
- Reuse verified cached outputs, restore stored artifacts and resume interrupted or failed runs.
- Preview changes, inspect prerequisites and select tasks affected by file or Git changes.

### History and evidence

- Identify unavailable executables during reproducibility checks without exposing their full paths.
- Distinguish missing inputs, non-file inputs and unavailable working directories in local reproducibility checks.
- Identify dependencies that changed or could not be verified during reproducibility checks.
- Identify missing environment variables in local reproducibility checks and final diagnostics without exposing their values.
- Explain run-level interruptions in diagnostics even when all tasks completed.
- Show changed or missing input paths in reproducibility checks and final run diagnostics.
- Identify changed dependency outputs by task and path in local diagnostics.
- Show affected input paths in local diagnostics when a task's inputs change during execution.
- Explore runs in a local English or Spanish dashboard, with task logs, timelines and reproducibility checks.
- Diagnose failed tasks and trace skipped tasks to their recorded causes with `runledger diagnose`.
- Add a reproducible failure and recovery example with a dashboard screenshot.
- Show failed or interrupted prerequisites for unrecorded planned tasks in diagnostics.
- Explore failure causes from the dashboard and open a failed task's details directly.
- Export failure diagnoses as Markdown and include them in failed GitHub Actions summaries.
- Show missing variable names, file paths and changed fields in local diagnoses.
- Recover intact staged entries after interrupted pruning with a preview and integrity checks.
- Distinguish planned tasks without execution records from added or removed tasks in comparisons.
- Compare exit codes, failure categories and retry outcomes between local runs and current portable bundles.
- Hide confirmed unchanged tasks in local and portable comparisons with `--changed-only`.
- Export Markdown, standalone HTML, JUnit XML and verified portable bundles.
- Diagnose failures and blocking links from verified portable bundles.
- Reject portable bundles with inconsistent retry outcomes or blocking links.
- Audit retry log ranges for truncation and overlap.
- Audit local storage and preview cleanup with count and age limits. Pin important runs to preserve their references.
- Compare timing budgets against a specific run, a pinned baseline or a median of comparable historical runs.

### GitHub Actions

- Run workflows from a composite action and publish summaries, optional JUnit reports and evidence bundles.
- Enforce wall-time and per-task regression budgets using local, pinned, historical or portable baselines.
