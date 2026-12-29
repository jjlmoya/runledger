# Monorepo deployment

Build an API and a worker from their own directories, then combine their
manifests into `build/deployment.json`. All declared file paths are relative
to the workflow directory, including those for tasks with `cwd`.

From the repository root, run the following. On Windows, replace `python3` with `py -3`.

```sh
python3 -m runledger run examples/monorepo/workflow.json deploy --jobs 2 --explain --language en
python3 -m runledger run examples/monorepo/workflow.json deploy --jobs 2 --explain --language en
```

The second run reuses all three results. Edit
`services/api/component.json` and run again. The API and deployment tasks
rebuild while the worker remains cached. The deployment waits for both services.

Use `python3 -m runledger doctor examples/monorepo/workflow.json deploy --hints`
to check prerequisites without running the build.
