# Timing budget example

This example simulates a slower sales aggregation while keeping the report output unchanged. The delay is controlled by `workload.json` so the difference is easy to observe on different machines.

Copy this directory to a temporary project before changing its files. From the repository root, with the virtual environment active, run the following against the copy.

~~~sh
runledger run PROJECT_DIR/workflow.json --no-cache --json
~~~

Save the returned run ID as `BEFORE_ID`. Change `aggregate_delay_seconds` in the copy's `workload.json` from `0.05` to `0.8`, then run again and save the new ID as `AFTER_ID`.

~~~sh
runledger run PROJECT_DIR/workflow.json --no-cache --json
runledger timing AFTER_ID --baseline BEFORE_ID --root PROJECT_DIR --max-task-regression 0.3 --json
runledger dashboard --root PROJECT_DIR --workflow PROJECT_DIR/workflow.json
~~~

The timing command exits with 1 when the simulated `summarize` slowdown exceeds the budget. The dashboard can compare the same runs under **Compare runs**. Both runs use `--no-cache` so the measurements have matching execution conditions. Real workloads and machine load can introduce additional variation.

For a historical baseline, run the original 0.05-second workload at least three times before changing it. Then compare the slower run against the median of those earlier runs.

~~~sh
runledger timing AFTER_ID --root PROJECT_DIR --baseline-history 10 --min-samples 3 --max-task-regression 0.3 --json
~~~

The JSON identifies the samples used. The command exits with 2 if fewer than three comparable samples are available.
