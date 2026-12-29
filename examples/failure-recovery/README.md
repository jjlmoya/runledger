# Diagnose and resume a failed workflow

The sample deliberately sets a limit of 10 units for 12 units of sales. The
`collect` task succeeds, `validate` fails, and `publish` is skipped. Copy this
directory to a temporary project before changing the rules.

From the repository root, run the following. On Windows, replace `python3` with `py -3`.

~~~sh
python3 -m runledger run PROJECT_DIR/workflow.json --keep-going --json
python3 -m runledger diagnose FAILED_ID --root PROJECT_DIR --markdown --language en
python3 -m runledger logs FAILED_ID validate --root PROJECT_DIR --stream stderr
~~~

Use the ID returned by the first command for `FAILED_ID`. Its exit code is 1
because validation failed. In the copy, change `maximum_units` in `rules.json`
from 10 to 20, then resume

~~~sh
python3 -m runledger run PROJECT_DIR/workflow.json --resume FAILED_ID --explain --language en
python3 -m runledger dashboard --root PROJECT_DIR --workflow PROJECT_DIR/workflow.json
~~~

Runledger verifies and resumes `collect`, reruns `validate` with the new rule,
and publishes the report. Select the failed run in the dashboard and choose
**Diagnose failures** to see why `publish` was blocked.
