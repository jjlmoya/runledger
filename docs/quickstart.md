# Your first Runledger project

This walkthrough creates a small sales report in a new directory. No repository checkout is needed.

## Install Runledger

Check your Python version before creating the virtual environment. On macOS or Linux, run `python3 --version`. If it is below 3.11, use an installed command such as `python3.11` in place of `python3`, or [install Python 3.11 or newer](https://www.python.org/downloads/). On Windows, check `py -3 --version` and use `py -3.11` if needed.

Create and activate the virtual environment. On macOS or Linux, run

```sh
python3 -m venv .venv
. .venv/bin/activate
```

On Windows PowerShell, run

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then install the [GitHub release](https://github.com/jjlmoya/runledger/releases/latest) and check the version

```sh
python -m pip install --use-feature=truststore https://github.com/jjlmoya/runledger/releases/download/v0.8.31/runledger-0.8.31-py3-none-any.whl
runledger --version
```

### Certificate errors

The install command uses the operating system certificate store. With pip 22.2 or newer and Python 3.10 or newer, `--use-feature=truststore` enables system certificates on older pip versions. See [pip's certificate documentation](https://pip.pypa.io/en/stable/topics/https-certificates/). If pip cannot verify GitHub's certificate, check your organization's certificate configuration or use the verified download below.

Download the wheel and `SHA256SUMS` from the [release page](https://github.com/jjlmoya/runledger/releases/latest). Compare the wheel's SHA-256 with its entry in `SHA256SUMS` before installing the downloaded file with `python -m pip install PATH_TO_WHEEL`.

On macOS, calculate the checksum with `shasum -a 256 PATH_TO_WHEEL`. On Linux, use `sha256sum PATH_TO_WHEEL`. On Windows PowerShell, use `Get-FileHash PATH_TO_WHEEL -Algorithm SHA256`. Avoid disabling TLS verification.

## Generate a report

Run these commands from the directory where you want to create `my-project`.

```sh
runledger init my-project --language en
runledger run my-project/workflow.json report --explain --language en
runledger run my-project/workflow.json report --explain --language en
runledger history --root my-project
```

The first run writes `my-project/build/report.md`. The second shows `summarize` and `report` as `cached` because their inputs and outputs still match. Each run has its own history entry.

## Change the input

Open `my-project/sales.csv`, change a `units` value, and repeat the run command. Both tasks run again and the report reflects the new total. The generated `workflow.json` declares the commands, inputs, outputs and dependency between the tasks.

## Explore the history

```sh
runledger dashboard --root my-project
```

Open the local address printed in the terminal if the browser does not open automatically. Select a run to inspect its tasks and outputs. Press Ctrl+C to stop the server. The project dashboard is read-only by default.

For more examples, visit the [visual use case catalog](use-cases.md). For command options, see the [English command reference](usage.en.md).

To practice recovering a failed run, create a second project with `runledger init recovery-demo --template failure-recovery --language en`. Follow the generated README to diagnose the failure, change the rule and resume.

To try incoming CSV files, run `runledger init inventory-demo --template inventory --language en`, then `runledger run inventory-demo/workflow.json report --explain --language en`. Add a receipt under `inventory-demo/receipts/` and repeat the run. Files under `receipts/drafts/` are excluded.

## Use an existing Python script

Preview the generated workflow and planned files before writing anything

```sh
runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --dry-run --language en
```

Use `--json` to capture the preview for a tool. Review the command arguments
before sharing the output, since arguments can contain private values.

From your project directory, create a workflow for a script you already have

```sh
runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --language en
runledger run workflow.json --explain --language en
```

The initializer creates only `workflow.json` and refuses to replace an existing one. Paths are relative to the project directory. The script is always included as an input. Repeat `--input` and `--output` for other files, and use `--arg=VALUE` for script arguments, including values starting with a dash.

The generated task also tracks local Python files reached through static imports, including imports inside those modules. For example, changing a local `helper.py` imported by `scripts/report.py` invalidates the cached result. Runledger checks the script directory, project root, `src` and project-relative entries in the task's `PYTHONPATH`.

For an existing workflow, add `"python_imports": "scripts/report.py"` to the task and keep the script in its `inputs` list.

For a task that runs `{python} -m sales.report`, use `sales/report.py` as the explicit input and `python_imports` path. Runledger tracks the package initializers and relative imports as well. See the [package entry point example](usage.en.md) for details.

You can generate this task directly from a local module instead

```sh
runledger init . --module sales.report --input data/sales.csv --output build/report.md --language en
runledger run workflow.json --explain --language en
```

Use `--module sales` for a package with `sales/__main__.py`. The initializer looks for the source in the project root and under `src/`. For a `src/` layout it sets `PYTHONPATH=src` in the generated task. If both locations contain the module, choose one before initializing.

Declare other files that affect the result with `--input` or `--input-glob`. Dynamic imports, installed packages, data files and imports loaded through custom mechanisms need explicit inputs. Use `--no-python-imports` if you manage all inputs yourself. Tracked tasks run with an isolated bytecode cache to avoid loading stale compiled files after rapid edits.

With at least one output, Runledger can reuse a verified result on the next run. Without outputs, caching is disabled. Your script must create its declared outputs. Arguments are saved in `workflow.json`, so avoid putting secrets in them. Review the generated workflow before running it.

For files that arrive over time, quote a glob so the shell leaves it intact. For example, in a project with an inventory script

```sh
runledger init . --script inventory.py --arg=reconcile --input-glob 'receipts/**/*.csv' --exclude-glob 'receipts/drafts/**' --pass-env WAREHOUSE_ID --output build/stock.json
```

Runledger discovers matching files on each run. Set `WAREHOUSE_ID` in your environment before running. Only the variable name is saved in the workflow; changing its value invalidates the cached result. Exclusions apply to glob matches, while explicit `--input` files remain tracked. Add `--require-input-globs` to block execution if any pattern has no files after exclusions. Repeat `--input-glob`, `--exclude-glob` or `--pass-env` as needed. The same options work with `task add`.

## Add a dependent script

For example, if the first script creates `build/report.md`, add a second script that reads it

```sh
runledger task add workflow.json publish --script scripts/publish.py --input build/report.md --output build/published.md --depends-on run
runledger run workflow.json publish --explain --language en
```

The initial task created by `init --script` is named `run`. Append `--dry-run` to preview the task definition and validate the workflow without changing the file. The same option works with `--module`. Add `--json` for machine-readable output.

Repeat `--depends-on` for additional prerequisites. Runledger validates the whole workflow before saving and rejects missing dependencies or shared outputs. The command rewrites the JSON with two-space indentation. Avoid editing the file concurrently and review the diff before committing it.

To rename the initial task and update its dependency references, preview `runledger task rename workflow.json run collect --dry-run`, then repeat without `--dry-run`. Existing run history keeps the original names.

To adjust an existing task, preview `runledger task update workflow.json publish --set 'timeout=60' --dry-run`, then repeat without `--dry-run`. Use `--add-input`, `--add-output` or `--add-dependency` to extend its lists. See [task updates](usage.en.md#update-an-existing-task) for removal and field options.

To remove the publishing task, run `runledger task remove workflow.json publish --dry-run` to preview, then repeat without `--dry-run`. Add `--cascade` to preview or remove dependent tasks as well. Files and run history are preserved.

## Run the workflow in GitHub Actions

From the repository root, generate a workflow for your existing project

```sh
runledger ci init workflow.json --target run
```

This creates `.github/workflows/runledger.yml` without overwriting an existing file. Omit `--target` to run all tasks, or repeat it for multiple targets. Add `--jobs 2` to allow two tasks to run concurrently. Review the generated file, add any Python dependency installation steps and configure required environment variables before committing it. The generated job runs on pushes and pull requests with read-only repository permissions.

The action is pinned to a verified Runledger release. GitHub-hosted runners start with a fresh local history, so results are not automatically cached across jobs. Avoid exposing secrets to untrusted pull request code.

To use a newer interpreter, add `--python-version 3.13`. The generated workflow uses that version for dependency installation and the action. The default is Python 3.11.

If your script needs Python packages, add `--requirements requirements.txt` to the command. The generated job installs that repository-relative file before running the action. You can include `.` in the requirements file to install your own Python package. Try the [release version checker](../examples/release-check/README.md) for a runnable example.
