"""Keep the legacy subdirectory action in sync with the root action."""

import argparse
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / ".github/actions/runledger/action.yml"
INSTALL = 'python -m pip install "$GITHUB_ACTION_PATH"'
LEGACY_INSTALL = 'python -m pip install "$GITHUB_ACTION_PATH/../../.."'


def legacy_content() -> str:
    source = (ROOT / "action.yml").read_text(encoding="utf-8")
    if source.count(INSTALL) != 1:
        raise ValueError("Root action must contain exactly one package install step")
    return source.replace(INSTALL, LEGACY_INSTALL)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update the legacy action")
    args = parser.parse_args()
    expected = legacy_content()
    if args.write:
        LEGACY.write_text(expected, encoding="utf-8", newline="\n")
    elif LEGACY.read_text(encoding="utf-8") != expected:
        parser.exit(1, "Legacy action differs. Run python -m tools.sync_action --write.\n")


if __name__ == "__main__":
    main()
