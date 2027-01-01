# Run a Python package as a workflow

This example uses a `src/` package with a relative import. The report task
reads a CSV and the publish task copies the resulting Markdown locally.

Install Runledger and activate its environment, then run from this directory

```sh
runledger init . --module sales_pipeline.report --input data/sales.csv --output build/report.md --language en
runledger task add workflow.json publish --module sales_pipeline.publish --input build/report.md --output build/published.md --depends-on run --language en
runledger run workflow.json publish --explain --language en
runledger run workflow.json publish --explain --language en
```

The second run reuses both results. Edit `data/sales.csv` or
`src/sales_pipeline/formatting.py` and run again to rebuild the report.
The generated tasks set `PYTHONPATH=src` and track local imports.
