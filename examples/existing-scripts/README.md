# Connect existing Python scripts

This example starts with two scripts and a CSV. Runledger creates the workflow
definition and tracks the files each script reads and writes.

With Runledger installed and its Python environment active, run from this directory

```sh
runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --language en
runledger task add workflow.json publish --script scripts/publish.py --input build/report.md --output build/published.md --depends-on run --language en
runledger run workflow.json publish --explain --language en
runledger run workflow.json publish --explain --language en
```

The second run reuses both tasks. Edit `data/sales.csv` and run the last command
again to rebuild the report and its local published copy. Inspect `workflow.json`
to see the commands, inputs, outputs and dependency. The scripts only write local
files under `build/`.
