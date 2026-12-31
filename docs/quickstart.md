# Your first Runledger project

Install the [latest GitHub release](https://github.com/jjlmoya/runledger/releases/latest) in an activated Python 3.11+ virtual environment first. This walkthrough creates a small sales report in a new directory. No repository checkout is needed.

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
