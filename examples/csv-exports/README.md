# Combine recurring CSV exports

This example groups daily service exports and sums requests in a Markdown report.
Copy this folder outside the repository before running the commands below.
Install Runledger and activate its environment first.

```sh
runledger init . --csv-directory exports --group-by service --sum-column requests --language en
runledger run workflow.json report --explain --language en
runledger run workflow.json report --explain --language en
```

The second run reuses both tasks. Move `new-export.csv` into `exports/` and
run the last command again. The API total changes from 260 to 295 requests in
`build/report.md`. Removing the file rebuilds the report again.

[Read the visual walkthrough](https://jjlmoya.github.io/runledger/use-cases/python-csv-directory-reports.html)
