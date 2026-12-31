# Release candidates

The **Release candidate** GitHub Actions workflow builds an installable wheel and source archive from a selected Git commit. It checks the distributions, smoke-tests the installed wheel and uploads a downloadable artifact with SHA-256 checksums. Candidates expire after 30 days.

## Generate a candidate

In GitHub, open **Actions → Release candidate → Run workflow** and select the branch or tag. The workflow records the exact commit SHA. You can also use the GitHub CLI from an authenticated account.

```sh
gh workflow run release-candidate.yml --repo jjlmoya/runledger --ref main
gh run list --repo jjlmoya/runledger --workflow release-candidate.yml --limit 5
gh run watch RUN_ID --repo jjlmoya/runledger --exit-status
```

Replace `RUN_ID` with the run ID. Find the full commit SHA on the workflow run page. Download the artifact using that SHA.

```sh
gh run download RUN_ID --repo jjlmoya/runledger --name runledger-candidate-COMMIT_SHA --dir candidate
```

The artifact contains a `.whl`, a `.tar.gz`, `candidate.json` and `SHA256SUMS`. The manifest records the version, commit, file sizes and hashes.

## Verify and install

From a checkout of the matching commit, verify the downloaded files against the commit shown by GitHub.

```sh
python3 tools/release_candidate.py verify candidate --commit COMMIT_SHA
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index candidate/runledger-0.1.0-py3-none-any.whl
runledger --version
```

Replace the wheel filename with the one in the candidate. On Windows, activate the environment with `.\.venv\Scripts\Activate.ps1` and use the downloaded wheel's filename. The source archive can be installed with `python -m pip install candidate/runledger-0.1.0.tar.gz` when build dependencies are available.

Checksums detect file changes. They do not authenticate the publisher on their own. Verify the run and commit in the personal GitHub repository before installing.

## Build locally

From a clean checkout, install the build frontend and use a new, empty output directory.

```sh
python3 -m pip install build
python3 -m build --outdir candidate
python3 tools/release_candidate.py create candidate --commit "$(git rev-parse HEAD)"
python3 tools/release_candidate.py verify candidate --commit "$(git rev-parse HEAD)"
```

The commit field identifies the intended source revision. A local build can include uncommitted changes, so use a clean checkout for release candidates. The workflow builds from a fresh checkout. Build environments can produce different archive bytes, so compare the checksums of the downloaded candidate itself.

This workflow creates a GitHub Actions artifact. Stable downloads are available from the [GitHub releases page](https://github.com/jjlmoya/runledger/releases). The PyPI name `runledger` belongs to another project, so do not upload this distribution under that name.
