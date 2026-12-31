"""Build the static Runledger site from real, isolated example runs."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import tempfile

from runledger.engine import run_workflow
from runledger.html_report import render_html_report
from runledger.model import load_workflow


ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> None:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Website output must be a new or empty directory")
    output.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "styles.css", "robots.txt", "sitemap.xml"):
        shutil.copyfile(ROOT / "website" / name, output / name)
    (output / "assets").mkdir()
    shutil.copyfile(ROOT / "docs/screenshots/overview.jpg", output / "assets/overview.jpg")
    (output / "reports").mkdir()
    with tempfile.TemporaryDirectory(prefix="runledger-website-") as temporary:
        root = Path(temporary)
        for example in ("basic", "failure-recovery"):
            shutil.copytree(ROOT / "examples" / example, root / example,
                            ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        basic = load_workflow(root / "basic/workflow.json")
        fresh = run_workflow(basic)
        cached = run_workflow(basic)
        failed = run_workflow(load_workflow(root / "failure-recovery/workflow.json"))
        if (fresh["status"] != "succeeded" or cached["status"] != "succeeded"
                or not all(task["status"] == "cached" for task in cached["tasks"])
                or failed["status"] != "failed"):
            raise RuntimeError("Example runs did not produce the expected results")
        for name, run, project in (("fresh", fresh, "basic"), ("cached", cached, "basic"),
                                   ("failed", failed, "failure-recovery")):
            report = render_html_report(run["id"], root / project, language="en")
            if str(root) in report:
                raise RuntimeError("Report contains a temporary local path")
            (output / "reports" / f"{name}.html").write_text(report, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.output)
    print(f"Website built in {args.output}")


if __name__ == "__main__":
    main()
