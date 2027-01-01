"""Verify the deployed browser builder and run its example with an installed wheel."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from tools.check_starters import fetch

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("workflow-builder.html", "workflow-builder.mjs", "workflow-builder-ui.mjs", "workflow-import.mjs")


def check_builder(python: Path, root: Path, env: dict[str, str], *, published: bool) -> None:
    if published:
        for name in ASSETS:
            actual = fetch(name).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            expected = (ROOT / "website" / name).read_text(encoding="utf-8")
            if actual != expected:
                raise ValueError(f"Published builder differs from checked-in source: {name}")

    # Execute only the checked-in builder after verifying the deployed assets.
    source = """
      import {buildWorkflow, exampleTasks} from './website/workflow-builder.mjs';
      import {importWorkflow} from './website/workflow-import.mjs';
      const original = buildWorkflow(exampleTasks()).workflow;
      const {tasks, metadata} = importWorkflow(JSON.stringify(original));
      console.log(JSON.stringify(buildWorkflow(tasks, metadata).workflow));
    """
    result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=ROOT, env=env,
                            capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
    workflow = json.loads(result.stdout)
    project = root / "builder-example"
    project.mkdir()
    for folder in ("scripts", "data"):
        shutil.copytree(ROOT / "examples/existing-scripts" / folder, project / folder)
    (project / "workflow.json").write_text(json.dumps(workflow), encoding="utf-8")
    records = project / ".runledger/runs"
    for expected in ("succeeded", "cached"):
        before = set(records.glob("*/record.json"))
        subprocess.run([str(python), "-m", "runledger", "run", "workflow.json", "publish"],
                       cwd=project, env=env, capture_output=True, check=True, timeout=60)
        added = set(records.glob("*/record.json")) - before
        if len(added) != 1:
            raise RuntimeError("Expected one new builder example run")
        tasks = json.loads(added.pop().read_text(encoding="utf-8"))["tasks"]
        if {task["name"]: task["status"] for task in tasks} != {"run": expected, "publish": expected}:
            raise RuntimeError("Unexpected builder example task states")
    if (project / "build/report.md").read_bytes() != (project / "build/published.md").read_bytes():
        raise RuntimeError("Builder example did not publish the report")
