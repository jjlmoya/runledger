# Contributing to Runledger

Bug reports, documentation fixes and code contributions are welcome. For a bug report, include the smallest workflow that reproduces the problem, your operating system and Python version, and the expected and actual results. Remove secrets from commands, environment values and logs before sharing them.

## Set up a checkout

Run these commands from the repository root with Python 3.11 or newer. Git is required for the Git integration tests. Node.js is needed for the dashboard tests.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
~~~

On Windows PowerShell, create the environment with `py -3 -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1`.

## Verify a change

~~~sh
python -m tools.profile_tests --top 15
node tests/dashboard_live.test.cjs
python -m runledger run runledger.dev.json --jobs 2 --language en
~~~

The Python test runner fails if it discovers no tests and prints the slowest tests. The last command runs the project's own workflow and stores its history in `.runledger/`. GitHub Actions also checks the installed package and runs tests on Linux, macOS and Windows.

Keep changes focused and add a regression test for behavior fixes. Update the [English command guide](docs/usage.en.md) when changing the CLI or workflow format. For dashboard changes, run the demo with `python -m runledger dashboard` and check the affected interaction in your browser.

The [distribution report](docs/distribution.md) documents how maintainers can review public GitHub signals.

For installation problems, use the [first-run issue template](https://github.com/jjlmoya/runledger/issues/new?template=first-run.md). For an example you would like to see, use the [workflow request template](https://github.com/jjlmoya/runledger/issues/new?template=use-case.md). Public issues should omit credentials, private paths and sensitive data.

## Preview the website

Build the site into a new or empty directory and serve it locally

```sh
python3 -m tools.build_website --output /tmp/runledger-site
python3 -m http.server --directory /tmp/runledger-site 8000
```

Open `http://localhost:8000`. The build runs isolated copies of the included examples and renders their reports. The [Pages workflow](.github/workflows/pages.yml) publishes the site from `main` when its inputs change.

The [workflow replay](https://jjlmoya.github.io/runledger/replay.html) uses the validated lifecycle events from those example runs. Run `node --test tests/replay.test.mjs` to check the replay state logic.

Open a pull request against `main` with a short description of the change and the checks you ran. If a check fails or is skipped, include that information in the pull request.
