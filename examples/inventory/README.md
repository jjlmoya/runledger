# Inventory batches

Reconcile receipt CSV files into `build/stock.json`, then produce
`build/report.md`. Files under `receipts/drafts/` are excluded from both the
workflow's input selection and the reconciliation command.

From the repository root, with the Python environment active, run

```sh
python -m runledger run examples/inventory/workflow.json report --explain
python -m runledger run examples/inventory/workflow.json report --explain
```

The second run should reuse both results. Add a CSV under this example's `receipts/` with
`warehouse,sku,units` columns and run again to see the cache invalidate. A
change under `receipts/drafts/` leaves the results cached. Negative units
represent stock leaving a warehouse.

Use `python -m runledger preview examples/inventory/workflow.json report` to
inspect the next run without executing commands. To check a recorded run
against current files, run

```sh
python -m runledger verify ID --inputs --root examples/inventory
```
