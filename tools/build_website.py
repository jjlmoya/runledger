"""Build the static Runledger site from real, isolated example runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from runledger import __version__
from runledger.engine import run_workflow
from runledger.events import run_journal
from runledger.html_report import render_html_report
from runledger.model import Workflow, load_workflow
from runledger.scaffold import initialize_csv_directory, initialize_script_project
from runledger.workflow_edit import add_script_task


ROOT = Path(__file__).resolve().parents[1]

STARTERS = {
    "basic": ("process.py", "measurements.csv", "workflow.json"),
    "inventory": ("inventory.py", "workflow.json", "receipts/day-01.csv", "receipts/day-02.csv",
                  "receipts/drafts/unapproved.csv"),
    "csv-exports": ("exports/day-01.csv", "exports/day-02.csv", "new-export.csv"),
    "failure-recovery": ("process.py", "workflow.json", "rules.json", "sales.csv"),
    "existing-scripts": ("scripts/report.py", "scripts/publish.py", "data/sales.csv"),
    "module-report": ("src/sales_pipeline/__init__.py", "src/sales_pipeline/formatting.py",
                      "src/sales_pipeline/report.py", "src/sales_pipeline/publish.py", "data/sales.csv"),
    "partitioned-sales": ("generate.py", "add_sale.py", "aggregate.py", "report.py", "workflow.json"),
}


def build_starter(name: str, destination: Path) -> None:
    """Package only the files needed to run the example in a fresh directory."""
    instructions = (f"Runledger {name} starter\n\n"
                    "Install Runledger first using https://jjlmoya.github.io/runledger/get-started.html\n"
                    "Activate the environment where Runledger is installed. From this directory run\n\n")
    if name == "csv-exports":
        instructions += ("  runledger init . --csv-directory exports --group-by service --sum-column requests --language en\n"
                         "  runledger run workflow.json report --explain --language en\n"
                         "  runledger run workflow.json report --explain --language en\n\n"
                         "Move new-export.csv into exports/ and run the report again.\n"
                         "The report in build/report.md includes the new requests.\n")
    elif name == "partitioned-sales":
        instructions += ("  python generate.py --rows 1000\n"
                         "  runledger run workflow.json report --explain --language en\n"
                         "  runledger run workflow.json report --explain --language en\n"
                         "  python add_sale.py east\n"
                         "  runledger run workflow.json report --explain --language en\n\n"
                         "The final run rebuilds east and report while west is reused.\n"
                         "Use a larger --rows value on a fresh directory to measure more work.\n")
    elif name == "module-report":
        instructions += ("  runledger init . --module sales_pipeline.report --input data/sales.csv --output build/report.md --language en\n"
                         "  runledger task add workflow.json publish --module sales_pipeline.publish --input build/report.md --output build/published.md --depends-on run --language en\n"
                         "  runledger run workflow.json publish --explain --language en\n"
                         "  runledger run workflow.json publish --explain --language en\n\n"
                         "The second run reuses both tasks. Edit data/sales.csv or\n"
                         "src/sales_pipeline/formatting.py and run again to rebuild the report.\n")
    elif name == "existing-scripts":
        instructions += ("  runledger init . --script scripts/report.py --input data/sales.csv --output build/report.md --language en\n"
                         "  runledger task add workflow.json publish --script scripts/publish.py --input build/report.md --output build/published.md --depends-on run --language en\n"
                         "  runledger run workflow.json publish --explain --language en\n"
                         "  runledger run workflow.json publish --explain --language en\n\n"
                         "The first two commands create workflow.json. The second run reuses both tasks.\n"
                         "Edit data/sales.csv and run again to rebuild build/published.md.\n")
    elif name == "failure-recovery":
        instructions += ("  runledger run workflow.json --keep-going --json\n\n"
                         "This intentionally exits with code 1. Copy the run ID from the JSON.\n"
                         "Replace FAILED_ID below with that ID, then inspect the failure\n\n"
                         "  runledger diagnose FAILED_ID --markdown --language en\n\n"
                         "Change maximum_units in rules.json from 10 to 20, then resume\n\n"
                         "  runledger run workflow.json --resume FAILED_ID --explain --language en\n\n"
                         "The collect task is resumed and the report appears in build/report.md.\n")
    else:
        instructions += ("  runledger run workflow.json report --explain --language en\n"
                         "  runledger run workflow.json report --explain --language en\n\n"
                         "The second run should reuse both task results. Edit a CSV and run again\n"
                         "to see the affected tasks rebuild. Results are in build/report.md.\n")
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        entries = {"README.txt": instructions.encode("utf-8")}
        for relative in STARTERS[name]:
            path = ROOT / "examples" / name / relative
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Starter file must be a regular file: {relative}")
            # Keep published starters identical across Git line-ending settings.
            entries[relative] = path.read_text(encoding="utf-8").encode("utf-8")
        for relative, content in sorted(entries.items()):
            info = ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content)


def recording(name: str, workflow: Workflow, run: dict) -> dict:
    """Export only task names, dependencies and lifecycle states for the public player."""
    events = run_journal(run["id"], workflow.root)
    steps = []
    for event in events:
        if event["event"] == "task_started":
            steps.append({"task": event["task"], "status": "running"})
        elif event["event"] == "task_finished":
            steps.append({"task": event["task"], "status": event["status"]})
        elif event["event"] == "run_finished":
            steps.append({"status": event["status"]})
    return {"name": name, "report": f"reports/{name}.html",
            "tasks": [{"name": task, "depends_on": list(workflow.tasks[task].depends_on)}
                      for task in workflow.plan()], "steps": steps}


def build_impact_demo(root: Path) -> list[dict]:
    """Record isolated, real runs after representative changes to the example."""
    cases = (
        ("unchanged", "No changes", "Run the same workflow again.", ["cached", "cached"]),
        ("sales", "New sales row", "Add a pen sale to the input CSV.", ["succeeded", "succeeded"]),
        ("publisher", "Publisher edit", "Add a review note in the publishing script.", ["cached", "succeeded"]),
        ("invalid", "Invalid CSV", "Add a row with an invalid unit count.", ["failed", "skipped"]),
    )
    results = []
    for key, title, description, expected in cases:
        project = root / ("impact-" + key)
        shutil.copytree(ROOT / "examples/existing-scripts", project,
                        ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        initialize_script_project(project, "scripts/report.py", inputs=["data/sales.csv"], outputs=["build/report.md"])
        add_script_task(project / "workflow.json", "publish", "scripts/publish.py", inputs=["build/report.md"],
                        outputs=["build/published.md"], depends_on=["run"])
        workflow = load_workflow(project / "workflow.json")
        initial = run_workflow(workflow, ["publish"])
        baseline = run_workflow(workflow, ["publish"])
        if initial["status"] != "succeeded" or [t["status"] for t in baseline["tasks"]] != ["cached", "cached"]:
            raise RuntimeError("Impact demo baseline did not run and cache successfully")
        if key in ("sales", "invalid"):
            with (project / "data/sales.csv").open("a", encoding="utf-8", newline="") as sales:
                sales.write("Pen,5\n" if key == "sales" else "Pen,invalid\n")
        elif key == "publisher":
            script = project / "scripts/publish.py"
            original = script.read_text(encoding="utf-8")
            marker = '    Path("build/published.md").write_text(report, encoding="utf-8")'
            if marker not in original:
                raise RuntimeError("Impact demo publisher changed unexpectedly")
            script.write_text(original.replace(marker, '    report += "\\nReviewed for publication.\\n"\n' + marker), encoding="utf-8")
        run = run_workflow(workflow, ["publish"], keep_going=True)
        tasks = [{"name": t["name"], "status": t["status"]} for t in run["tasks"]]
        if [t["status"] for t in tasks] != expected:
            raise RuntimeError(f"Unexpected impact demo results for {key}")
        report = (project / "build/published.md").read_text(encoding="utf-8") if run["status"] == "succeeded" else None
        results.append({"key": key, "title": title, "description": description, "status": run["status"],
                        "tasks": tasks, "report": report})
    return results


def build(output: Path) -> None:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Website output must be a new or empty directory")
    output.mkdir(parents=True, exist_ok=True)
    for name in ("replay.html", "replay.mjs", "impact-demo.html", "impact-demo.mjs", "workflow-builder.html",
                 "workflow-builder.mjs", "workflow-builder-ui.mjs", "workflow-import.mjs", "styles.css", "robots.txt", "sitemap.xml"):
        shutil.copyfile(ROOT / "website" / name, output / name)
    home = (ROOT / "website/index.html").read_text(encoding="utf-8")
    (output / "index.html").write_text(home.replace("{{VERSION}}", __version__), encoding="utf-8")
    guide = (ROOT / "website/get-started.html").read_text(encoding="utf-8")
    (output / "get-started.html").write_text(guide.replace("{{VERSION}}", __version__), encoding="utf-8")
    shutil.copytree(ROOT / "website" / "use-cases", output / "use-cases")
    from tools.benchmark_partitioned import measure
    benchmark = measure(rows=50_000, samples=3)
    (output / "partitioned-benchmark.json").write_text(json.dumps(benchmark, indent=2) + "\n", encoding="utf-8")
    guide = output / "use-cases/partitioned-python-sales.html"
    page = guide.read_text(encoding="utf-8")
    values = {"ROWS": f"{benchmark['rows_per_region']:,}", "SAMPLES": str(benchmark["samples"]),
              "PYTHON": benchmark["python"], "SYSTEM": benchmark["system"]}
    timings = {name: benchmark[name + "_seconds"] for name in ("fresh", "cached", "changed", "forced")}
    maximum = max(timings.values())
    for name, seconds in timings.items():
        values[name.upper()] = f"{seconds:.3f}"
        values[name.upper() + "_WIDTH"] = f"{100 * seconds / maximum:.1f}"
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    guide.write_text(page, encoding="utf-8")
    (output / "assets").mkdir()
    for name in ("overview.jpg", "catalog-basic.jpg", "catalog-inventory.jpg", "catalog-csv-exports.jpg", "catalog-existing-scripts.jpg",
                 "catalog-module-report.jpg", "diagnosis.jpg", "cache.jpg"):
        shutil.copyfile(ROOT / "docs/screenshots" / name, output / "assets" / name)
    shutil.copyfile(ROOT / "docs/visuals/cache-journey.svg", output / "assets/cache-journey.svg")
    shutil.copyfile(ROOT / "docs/visuals/social-preview.png", output / "assets/social-preview.png")
    (output / "reports").mkdir()
    (output / "starters").mkdir()
    for name in STARTERS:
        build_starter(name, output / "starters" / f"{name}.zip")
    with tempfile.TemporaryDirectory(prefix="runledger-website-") as temporary:
        root = Path(temporary)
        (output / "impact-demo.json").write_text(json.dumps(build_impact_demo(root), indent=2) + "\n", encoding="utf-8")
        for example in ("basic", "failure-recovery", "inventory"):
            shutil.copytree(ROOT / "examples" / example, root / example,
                            ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        basic = load_workflow(root / "basic/workflow.json")
        fresh = run_workflow(basic)
        cached = run_workflow(basic)
        failure_workflow = load_workflow(root / "failure-recovery/workflow.json")
        failed = run_workflow(failure_workflow, keep_going=True)
        inventory_workflow = load_workflow(root / "inventory/workflow.json")
        inventory = run_workflow(inventory_workflow)
        exports = root / "csv-exports"
        shutil.copytree(ROOT / "examples/csv-exports", exports)
        initialize_csv_directory(exports, "exports", group_by="service", sum_column="requests")
        exports_workflow = load_workflow(exports / "workflow.json")
        exports_fresh = run_workflow(exports_workflow, ["report"])
        exports_cached = run_workflow(exports_workflow, ["report"])
        shutil.move(exports / "new-export.csv", exports / "exports/day-03.csv")
        exports_changed = run_workflow(exports_workflow, ["report"])
        export_report = (exports / "build/report.md").read_text(encoding="utf-8")
        export_guide = (output / "use-cases/python-csv-directory-reports.html").read_text(encoding="utf-8")
        if ([t["status"] for t in exports_fresh["tasks"]] != ["succeeded", "succeeded"]
                or [t["status"] for t in exports_cached["tasks"]] != ["cached", "cached"]
                or [t["status"] for t in exports_changed["tasks"]] != ["succeeded", "succeeded"]
                or "| api | 3 | 295 |" not in export_report
                or any(line not in export_guide for line in export_report.splitlines() if line.startswith("|"))):
            raise RuntimeError("CSV exports example did not produce the expected report")
        scripts = root / "existing-scripts"
        shutil.copytree(ROOT / "examples/existing-scripts", scripts,
                        ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        initialize_script_project(scripts, "scripts/report.py", inputs=["data/sales.csv"], outputs=["build/report.md"])
        add_script_task(scripts / "workflow.json", "publish", "scripts/publish.py", inputs=["build/report.md"],
                        outputs=["build/published.md"], depends_on=["run"])
        scripts_workflow = load_workflow(scripts / "workflow.json")
        scripts_run = run_workflow(scripts_workflow, ["publish"])
        scripts_cached = run_workflow(scripts_workflow, ["publish"])
        modules = root / "module-report"
        shutil.copytree(ROOT / "examples/module-report", modules,
                        ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
        initialize_script_project(modules, module="sales_pipeline.report", inputs=["data/sales.csv"],
                                  outputs=["build/report.md"])
        add_script_task(modules / "workflow.json", "publish", module="sales_pipeline.publish",
                        inputs=["build/report.md"], outputs=["build/published.md"], depends_on=["run"])
        modules_workflow = load_workflow(modules / "workflow.json")
        modules_run = run_workflow(modules_workflow, ["publish"])
        modules_cached = run_workflow(modules_workflow, ["publish"])
        if (fresh["status"] != "succeeded" or cached["status"] != "succeeded"
                or not all(task["status"] == "cached" for task in cached["tasks"])
                or inventory["status"] != "succeeded" or failed["status"] != "failed"
                or not any(task["name"] == "publish" and task["status"] == "skipped" for task in failed["tasks"])
                or scripts_run["status"] != "succeeded" or scripts_cached["status"] != "succeeded"
                or not all(task["status"] == "cached" for task in scripts_cached["tasks"])
                or modules_run["status"] != "succeeded" or modules_cached["status"] != "succeeded"
                or not all(task["status"] == "cached" for task in modules_cached["tasks"])):
            raise RuntimeError("Example runs did not produce the expected results")
        recordings = [recording("fresh", basic, fresh), recording("cached", basic, cached),
                      recording("failed", failure_workflow, failed)]
        (output / "recordings.json").write_text(json.dumps(recordings, indent=2) + "\n", encoding="utf-8")
        for name, run, project in (("fresh", fresh, "basic"), ("cached", cached, "basic"),
                                   ("failed", failed, "failure-recovery"), ("inventory", inventory, "inventory"),
                                   ("csv-exports", exports_changed, "csv-exports"),
                                   ("csv-exports-cached", exports_cached, "csv-exports"),
                                   ("existing-scripts", scripts_cached, "existing-scripts"),
                                   ("module-report", modules_cached, "module-report")):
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
