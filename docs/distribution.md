# Distribution and adoption signals

Runledger tracks public GitHub signals to see whether people can discover and download it. These observations cannot establish how many people use the tool.

## Collect a report

With Python 3.11+ and the GitHub CLI installed, run from the checkout

```sh
python3 tools/distribution_report.py
python3 tools/distribution_report.py --json
python3 tools/distribution_report.py --compare docs/distribution-baseline.json
python3 tools/distribution_report.py --snapshot current-distribution.json
```

On Windows, use `py -3` in place of `python3`. The script reads repository metadata and published release assets through `gh api`. GitHub CLI may use its configured authentication. The report contains public counts only and writes nothing to the repository.

`--snapshot` creates a new JSON file and refuses to overwrite an existing one. Use that file with `--compare` in a later observation. With `--json --compare`, the output contains `current` and `comparison` objects. New and removed assets are identified separately from changes to existing counters.

The [Distribution report workflow](https://github.com/jjlmoya/runledger/actions/workflows/distribution.yml) runs on Mondays at 08:17 UTC and can also be started manually. It compares against the checked-in [baseline](distribution-baseline.json) and uploads the report and current snapshot as an artifact retained for 90 days. The baseline changes only when a maintainer deliberately updates it. Download snapshots to compare individual weeks locally.

Compare observations over time. Stars and forks indicate interest, while wheel and source downloads indicate distribution activity. Asset counts include repeated downloads, automated checks and maintainers' own verification. Different assets can be downloaded by the same person. GitHub's open issue count also includes pull requests.

## Initial observation

On 2026-12-31, the repository had 0 stars, 0 forks and 0 open issues or pull requests. The v0.1.0 wheel and source archive each showed 2 downloads. Release verification included downloads by the maintainer, so these counts provide no evidence of external adoption. [Release details](https://github.com/jjlmoya/runledger/releases/tag/v0.1.0) remain available for independent checking.

## How to use the findings

Review changes in counts alongside issues and feedback. Prioritize improvements to installation and the first workflow when users report friction. Use the [quickstart](quickstart.md) and [visual use cases](use-cases.md) to make the value concrete. Avoid interpreting a download increase as a count of active users.
