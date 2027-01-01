"""Verify the generated Actions pin against its published GitHub release."""

from __future__ import annotations

import base64
import json
import re
import subprocess

from runledger.ci_scaffold import ACTION_REF, ACTION_VERSION


def github_api(path: str) -> dict:
    response = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8",
                              check=True, timeout=60)
    return json.loads(response.stdout)


def verify_pin(api=github_api, *, action_ref: str = ACTION_REF, version: str = ACTION_VERSION) -> None:
    match = re.fullmatch(r"jjlmoya/runledger@([0-9a-f]{40})", action_ref)
    if not match or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a full Runledger commit SHA and release version")
    sha = match.group(1)
    base = "repos/jjlmoya/runledger"
    release = api(f"{base}/releases/tags/v{version}")
    if (release.get("draft") or release.get("prerelease") or not release.get("published_at")
            or release.get("tag_name") != f"v{version}"):
        raise ValueError("The action pin must refer to a published stable release")
    if api(f"{base}/commits/v{version}").get("sha") != sha:
        raise ValueError("The action SHA does not match the release tag")
    source = api(f"{base}/contents/runledger/__init__.py?ref={sha}")
    if source.get("encoding") != "base64":
        raise ValueError("Unexpected version source encoding")
    contents = base64.b64decode(source["content"]).decode("utf-8")
    if not re.search(rf'^__version__ = "{re.escape(version)}"$', contents, re.MULTILINE):
        raise ValueError("The pinned action package version does not match the release")


def main() -> None:
    verify_pin()
    print(f"Verified published action pin {ACTION_REF} (v{ACTION_VERSION})")


if __name__ == "__main__":
    main()
