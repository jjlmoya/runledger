"""Generate the README's cache comparison from isolated example runs."""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path
import shutil
import tempfile

from runledger.engine import run_workflow
from runledger.model import load_workflow


ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "docs/visuals/cache-journey.svg"
STAGES = ("First run", "Run again", "Edit the CSV")
LABELS = {"succeeded": ("Ran", "#dbeafe", "#1e40af"), "cached": ("Reused", "#dcfce7", "#166534")}


def collect() -> list[list[tuple[str, str]]]:
    """Run the same two-task report before and after a CSV edit."""
    with tempfile.TemporaryDirectory(prefix="runledger-illustration-") as temporary:
        project = Path(temporary) / "basic"
        shutil.copytree(ROOT / "examples/basic", project,
                        ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        workflow = load_workflow(project / "workflow.json")
        runs = [run_workflow(workflow), run_workflow(workflow)]
        with (project / "measurements.csv").open("a", encoding="utf-8", newline="") as stream:
            stream.write("api,10\n")
        runs.append(run_workflow(workflow))
        stages = [[(task["name"], task["status"]) for task in run["tasks"]] for run in runs]
        expected = [[("summarize", "succeeded"), ("report", "succeeded")],
                    [("summarize", "cached"), ("report", "cached")],
                    [("summarize", "succeeded"), ("report", "succeeded")]]
        if stages != expected or any(run["status"] != "succeeded" for run in runs):
            raise RuntimeError(f"Unexpected example results: {stages}")
        return stages


def render(stages: list[list[tuple[str, str]]]) -> str:
    panels = []
    for index, (title, tasks) in enumerate(zip(STAGES, stages, strict=True)):
        x = 26 + index * 334
        rows = []
        for row, (name, status) in enumerate(tasks):
            label, background, foreground = LABELS[status]
            y = 131 + row * 57
            rows.append(f'<rect x="{x + 16}" y="{y}" width="292" height="45" rx="9" fill="#ffffff"/>'
                        f'<text x="{x + 30}" y="{y + 28}" fill="#19332d" font-size="17" font-weight="600">{escape(name)}</text>'
                        f'<rect x="{x + 215}" y="{y + 8}" width="78" height="29" rx="14" fill="{background}"/>'
                        f'<text x="{x + 254}" y="{y + 28}" text-anchor="middle" fill="{foreground}" font-size="14" font-weight="700">{label}</text>')
        panels.append(f'<rect x="{x}" y="73" width="324" height="190" rx="16" fill="#eaf1ed"/>'
                      f'<text x="{x + 18}" y="108" fill="#19332d" font-size="20" font-weight="700">{index + 1}. {escape(title)}</text>'
                      + "".join(rows))
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="307" viewBox="0 0 1040 307" '
            'role="img" aria-labelledby="title description">'
            '<title id="title">Runledger cache comparison</title>'
            '<desc id="description">The report and summary run first, reuse their results on the next run, '
            'and run again after the CSV changes. Generated from the basic example.</desc>'
            '<rect width="1040" height="307" rx="20" fill="#14342d"/>'
            '<g font-family="system-ui, -apple-system, Segoe UI, sans-serif">'
            '<text x="26" y="46" fill="#ffffff" font-size="25" font-weight="700">See what runs on each pass</text>'
            + "".join(panels)
            + '<text x="26" y="289" fill="#d5e7dc" font-size="15">Actual task results from the basic CSV example</text>'
            '</g></svg>\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the checked-in illustration")
    parser.add_argument("--output", type=Path, default=DESTINATION)
    args = parser.parse_args()
    svg = render(collect())
    if args.check:
        if args.output.read_text(encoding="utf-8") != svg:
            raise SystemExit("Cache illustration is out of date")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
