"""Verify the deployed browser builder and run its example with an installed wheel."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from tools.check_starters import fetch

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("workflow-builder.html", "workflow-builder.mjs", "workflow-builder-ui.mjs", "workflow-import.mjs", "styles.css")


def check_builder(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    if published:
        for name in ASSETS:
            actual = fetch(name).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            expected = (ROOT / "website" / name).read_text(encoding="utf-8")
            if actual != expected:
                raise ValueError(f"Published builder differs from checked-in source: {name}")

    # Execute only the checked-in builder after verifying the deployed assets.
    source = """
      import {buildWorkflow, exampleTasks, exampleModuleTasks} from './website/workflow-builder.mjs';
      import {importWorkflow} from './website/workflow-import.mjs';
      import {readFileSync} from 'node:fs';
      const workflows = {};
      for (const [name, tasks] of [["scripts", exampleTasks()], ["modules", exampleModuleTasks()]]) {
        const original = buildWorkflow(tasks).workflow;
        Object.assign(original.tasks.run, {timeout: 10, retries: 1, retry_codes: [1], resources: ["report"]});
        const imported = importWorkflow(JSON.stringify(original));
        imported.tasks[0].timeout = "30";
        workflows[name] = buildWorkflow(imported.tasks, imported.metadata).workflow;
      }
      const inventory = importWorkflow(readFileSync('examples/inventory/workflow.json', 'utf8'));
      inventory.tasks[0].passEnv = 'WAREHOUSE_ID';
      workflows.inventory = buildWorkflow(inventory.tasks, inventory.metadata).workflow;
      console.log(JSON.stringify(workflows));
    """
    result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=ROOT, env=env,
                            capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
    workflows = json.loads(result.stdout)
    for name, example, folders in (("scripts", "existing-scripts", ("scripts", "data")),
                                   ("modules", "module-report", ("src", "data"))):
        options = workflows[name]["tasks"]["run"]
        if (options["timeout"], options["retries"], options["retry_codes"], options["resources"]) != (30, 1, [1], ["report"]):
            raise RuntimeError("Builder did not preserve execution settings")
        project = root / ("builder-example" if name == "scripts" else "builder-module-example")
        project.mkdir()
        for folder in folders:
            shutil.copytree(ROOT / "examples" / example / folder, project / folder)
        (project / "workflow.json").write_text(json.dumps(workflows[name]), encoding="utf-8")
        records = project / ".runledger/runs"
        def run(expected: str) -> None:
            before = set(records.glob("*/record.json"))
            subprocess.run([str(python), "-m", "runledger", "run", "workflow.json", "publish"],
                           cwd=project, env=env, capture_output=True, check=True, timeout=60)
            added = set(records.glob("*/record.json")) - before
            if len(added) != 1:
                raise RuntimeError("Expected one new builder example run")
            tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
            if {task["name"]: task["status"] for task in tasks} != {"run": expected, "publish": expected}:
                raise RuntimeError(f"Unexpected {name} builder example task states")
        run("succeeded")
        run("cached")
        if (project / "build/report.md").read_bytes() != (project / "build/published.md").read_bytes():
            raise RuntimeError("Builder example did not publish the report")
        if name == "modules":
            formatting = project / "src/sales_pipeline/formatting.py"
            formatting.write_text(formatting.read_text(encoding="utf-8").replace("return value", 'return "Item " + value'),
                                  encoding="utf-8")
            run("succeeded")
            if "Item " not in (project / "build/published.md").read_text(encoding="utf-8"):
                raise RuntimeError("Builder example did not rebuild after a relative import changed")

    inventory = root / "builder-inventory-example"
    shutil.copytree(ROOT / "examples/inventory", inventory,
                    ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__", "workflow.json"))
    document = workflows["inventory"]
    options = document["tasks"]["reconcile"]
    if (options["input_globs"], options["input_excludes"], options["require_input_globs"], options["pass_env"]) != (
            ["receipts/**/*.csv"], ["receipts/drafts/**"], True, ["WAREHOUSE_ID"]):
        raise RuntimeError("Builder did not preserve inventory input settings")
    (inventory / "workflow.json").write_text(json.dumps(document), encoding="utf-8")
    inventory_env = {**env, "WAREHOUSE_ID": "example"}

    def run_inventory(expected: str) -> None:
        records = inventory / ".runledger/runs"
        before = set(records.glob("*/record.json"))
        subprocess.run([str(python), "-m", "runledger", "run", "workflow.json", "report"],
                       cwd=inventory, env=inventory_env, capture_output=True, check=True, timeout=60)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new inventory run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if {task["name"]: task["status"] for task in tasks} != {"reconcile": expected, "report": expected}:
            raise RuntimeError("Unexpected inventory builder task states")

    run_inventory("succeeded")
    run_inventory("cached")
    receipt = inventory / "receipts/day-01.csv"
    receipt.write_text(receipt.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    run_inventory("succeeded")
