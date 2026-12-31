# Check Python release versions

This workflow checks that release versions increase according to Python packaging
rules and writes a Markdown release history. It uses the third-party
`packaging` library, pinned in `requirements.txt`. The workflow also tracks the local `version_rules.py` import, so editing the validation rules invalidates the cached report.

From the repository root, create a virtual environment and install the dependency
with the Python interpreter you will use for Runledger. On macOS or Linux

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r examples/release-check/requirements.txt
python -m runledger run examples/release-check/workflow.json report --explain --language en
python -m runledger run examples/release-check/workflow.json report --explain --language en
```

On Windows, activate `.venv\Scripts\Activate.ps1` after creating the environment
with `py -3 -m venv .venv`. The second run should reuse the result. In a copy of
this example, reverse two versions in `versions.json` to see validation fail.

The repository's [generated Actions workflow](../../.github/workflows/runledger.yml)
installs the requirements before running the action. To generate the same
configuration in your repository, run

```sh
python -m runledger ci init examples/release-check/workflow.json --target report --requirements examples/release-check/requirements.txt --python-version 3.13 --jobs 2
```
