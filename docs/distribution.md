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

## Inspect repository traffic locally

GitHub provides rolling traffic windows for maintainers with repository push
access. Use an authenticated GitHub CLI to inspect views, clones, popular
referrers and paths locally

```sh
mkdir -p .runledger
python3 -m tools.traffic_report --snapshot .runledger/traffic-first.json
python3 -m tools.traffic_report --compare .runledger/traffic-first.json \
  --snapshot .runledger/traffic-next.json
```

On Windows, use `py -3` in place of `python3` and create the directory first.
The ignored `.runledger/` directory keeps these snapshots out of normal Git
commits. Traffic data can include sensitive referrers and paths. Review it
before sharing. The weekly public report does not collect or publish this data.

The comparison shows daily counters entering, leaving or changing within
GitHub's rolling window. Unique counts cannot be added across days or windows.
Clones and views can include automated checks and maintainer activity. GitHub
returns only its popular referrers and paths, so the lists are incomplete.

## Verify the public first run

The [Public first run workflow](https://github.com/jjlmoya/runledger/actions/workflows/public-first-run.yml) checks the deployed installation guide on macOS, Windows and Linux each Wednesday. It compares the public wheel with its release SHA-256 checksum and pins the pip download to that digest. It installs the linked wheel in a fresh environment without the pip cache, creates a report, checks cache reuse and starts the dashboard. Run it manually with `python3 tools/check_first_run.py --published` when `curl` is available. The check compares deployed commands with the checked-in guide before executing them. Automated downloads contribute to release asset counters.

The checksum and wheel come from the same GitHub release. This check detects a mismatch between the published files. It does not independently authenticate the publisher.

The check also verifies that the homepage's structured software metadata points to this repository and the same release as the install guide. The install guide identifies the GitHub release to distinguish this project from the unrelated PyPI package with the same name. Search engines may choose whether and when to use the metadata.

The same workflow checks that each published use case guide links to its downloadable starter and that the archive contents match the tested example sources. Run `python3 -m tools.check_starters` from the checkout with `curl` available to repeat that check. The verifier compares files without extracting or executing downloaded archives.

The [browser workflow builder](https://jjlmoya.github.io/runledger/workflow-builder.html) generates Python script task definitions locally without sending entered paths to a server. The builder supports Python scripts and local modules in root or src layouts. It can import compatible workflows for editing, including the src-layout PYTHONPATH setting. Input patterns, exclusions, required matches and environment variable names can be edited. Timeouts, retry counts and delays can also be edited. Imported retry codes and resources are preserved. Other unsupported fields cause import to stop before replacing the form. An optional folder picker suggests Python scripts and input paths using file names only. Common dependency and hidden folders are excluded from suggestions. It checks task names, dependencies, execution settings and declared files before allowing a download. It checks dependencies for outputs matched by input patterns. Run `runledger validate workflow.json` in the project to check the local paths. The test suite checks generated examples against the Runledger parser and executes them, including inventory rebuilds after a receipt changes.

The first-run check also follows the existing Python scripts and package module guides with the installed wheel. It compares the published commands and starters against the checked-in sources before running them in temporary directories, then checks fresh execution, cache reuse and rebuilding after a CSV change. The module example also checks invalidation after a relative import changes.

It also follows the GitHub Actions evidence guide, generating a workflow from the published CSV starter and checking that it requests a bundle, JUnit output and an artifact upload. The test matrix separately exercises a failed run with the pinned public action and verifies the downloaded evidence.

The public first-run check also compares the deployed browser builder assets with the checkout and runs its generated example using the installed public wheel. This check requires Node.js 22+ for the builder module. The browser test separately verifies folder selection and downloading in Chrome.

The partitioned sales guide is also exercised with the installed wheel. The check verifies that changing east data rebuilds east and the report while west is reused. The site's timing chart is generated from a separate measured run during the site build. It includes local execution overhead and is specific to the build machine.

## Verify the generated action pin

The action smoke test verifies that the default `ci init` pin matches the commit of a published stable release and that the package at that commit reports the same version. Run `python3 -m tools.check_action_pin` with an authenticated GitHub CLI to repeat the check. When updating the pin, update `ACTION_VERSION`, `ACTION_REF`, the generated example workflow and the smoke-test references together. A release commit can only be pinned after it exists and has been verified.

## Measure search visibility

The weekly workflow also searches public GitHub repositories for a fixed set of Python workflow queries. It uploads a separate search report and snapshot. Run it locally with the GitHub CLI authenticated.

```sh
python3 -m tools.search_visibility
python3 -m tools.search_visibility --compare docs/search-visibility-baseline.json
python3 -m tools.search_visibility --snapshot search-current.json
```

The [initial search snapshot](search-visibility-baseline.json) records the first page of up to 100 results per query, using GitHub's default ranking. A missing position means the repository was outside the sampled results. Incomplete searches are labeled separately. Rankings can change as GitHub indexes repositories. They do not measure visits, installations or users. Search requests are subject to GitHub API rate limits.

The focused report tracks queries about CSV workflows, incremental execution, caching and dashboards. It uses a separate [baseline](search-focus-baseline.json) so the original general-query history stays comparable. Run it locally with

```sh
python3 -m tools.search_visibility --focus --compare docs/search-focus-baseline.json
```

The weekly workflow uploads this report as `search-focus`. Search results can include similarly named projects. The published installation guide points directly to this repository's release because the PyPI package named `runledger` belongs to another project.

## Collect feedback

The first-run guide links to a public [setup problem template](https://github.com/jjlmoya/runledger/issues/new?template=first-run.md). The homepage and README also link to a [workflow request template](https://github.com/jjlmoya/runledger/issues/new?template=use-case.md). These links open GitHub only when selected. Ask reporters to remove private data and credentials. Review the resulting issues alongside the public signals before prioritizing changes.

## Initial observation

On 2026-12-31, the repository had 0 stars, 0 forks and 0 open issues or pull requests. The v0.1.0 wheel and source archive each showed 2 downloads. Release verification included downloads by the maintainer, so these counts provide no evidence of external adoption. [Release details](https://github.com/jjlmoya/runledger/releases/tag/v0.1.0) remain available for independent checking.

## Observation on 2027-01-01

The [general search snapshot](search-visibility-2027-01-01.json) and
[focused search snapshot](search-focus-2027-01-01.json) place the repository at
6 for `python workflow runner csv` and 85 for `python workflow cache`.
Several broader queries returned no position in the first 100 results.
The repository had 0 stars, 0 forks and 0 open issues or pull requests.
The v0.8.20 wheel had 11 downloads at the time of collection. Automated
verification and maintainer downloads are included, so external adoption remains
unknown. These observations motivated making the CSV guide work with an
existing file and user-selected columns.

### CSV search sample

The [before](csv-search-before.json) and [after](csv-search-after.json)
observations sample the first 100 GitHub repository results for
`python csv directory`, `python csv batch processing` and
`python csv workflow`. The repository appeared at position 88 for the
second query in the later sample. It was absent from the other two samples.
The samples were collected minutes apart around a repository description
and topic update. Search rankings fluctuate, so the change cannot be attributed
to that update. These results do not establish visits or adoption.

To repeat the sample, use the same search function as the weekly report

```sh
python3 - <<'PY'
from tools.search_visibility import search
for query in ("python csv directory", "python csv batch processing", "python csv workflow"):
    print(query, search(query))
PY
```

### Report-oriented search sample

On 2027-01-01, a sample found no position for
`python csv report automation` in the first 100 results, or for
`python csv directory reports` and `python workflow failure recovery` in
their complete result sets of 58 and 40 repositories. The repository description
was then updated to name CSV report automation, and the `csv-processing` and
`report-generation` topics were added. An immediate repeat still found no
position for any of the three queries. Indexing and ranking can take time.
This observation does not establish an effect on visits or adoption.

```sh
python3 - <<'PY'
from tools.search_visibility import search
for query in ("python csv report automation", "python csv directory reports", "python workflow failure recovery"):
    print(query, search(query))
PY
```

## How to use the findings

Review changes in counts alongside issues and feedback. Prioritize improvements to installation and the first workflow when users report friction. Use the [quickstart](quickstart.md) and [visual use cases](use-cases.md) to make the value concrete. Avoid interpreting a download increase as a count of active users.
