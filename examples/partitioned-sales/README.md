# Rebuild only the changed sales region

Generate deterministic sales CSVs for two regions. Each region is aggregated
independently, then a report combines both results. No third-party packages are needed.

From this directory, with Runledger installed or available as `python -m runledger`:

```sh
python generate.py --rows 100000
runledger run workflow.json report --explain --language en
runledger run workflow.json report --explain --language en
python add_sale.py east
runledger run workflow.json report --explain --language en
```

The second run reuses all three tasks. After adding a sale, `east` and `report`
run again while `west` stays cached. The output is `build/report.md`.
Use `py -3` in place of `python` on Windows if needed. The generator refuses to
overwrite existing CSVs. Choose a smaller row count for a quick test.

From the repository root, `python -m tools.benchmark_partitioned` measures the
fresh, cached and single-region runs in a temporary directory. Timings depend on
the machine and include Runledger's file checks and recording overhead.
