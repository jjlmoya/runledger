# Inventory batches

Reconcile receipt CSV files into `build/stock.json`, then produce
`build/report.md`. Files under `receipts/drafts/` are excluded from both the
workflow's input selection and the reconciliation command.
The reconciliation task requires at least one matching receipt file after
exclusions. If none are available, Runledger blocks the task before it can
produce an empty stock report. Run `doctor` to check the input pattern.

```sh
python3 -m runledger doctor examples/inventory/workflow.json report --language en
```

From the repository root, run the following. On Windows, replace `python3` with `py -3`.

```sh
python3 -m runledger run examples/inventory/workflow.json report --explain --language en
python3 -m runledger run examples/inventory/workflow.json report --explain --language en
```

The second run should reuse both results. Add a CSV under this example's `receipts/` with
`warehouse,sku,units` columns and run again to see the cache invalidate. A
change under `receipts/drafts/` leaves the results cached. Negative units
represent stock leaving a warehouse.

Use `python3 -m runledger preview examples/inventory/workflow.json report` to
inspect the next run without executing commands. To check a recorded run
against current files, run

```sh
python3 -m runledger verify ID --inputs --root examples/inventory
```
