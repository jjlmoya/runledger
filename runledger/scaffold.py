"""Create a portable example project without replacing existing files."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .model import WorkflowError


_TASKS = '''\
import csv
import json
import sys
from collections import Counter
from pathlib import Path


def summarize():
    totals = Counter()
    with Path("sales.csv").open(encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source)
        if not rows.fieldnames or not {"product", "units"}.issubset(rows.fieldnames):
            raise ValueError("sales.csv needs product and units columns")
        for row in rows:
            product, units = (row["product"] or "").strip(), int(row["units"] or "")
            if not product or units < 0:
                raise ValueError("Product must be nonempty and units must be nonnegative")
            totals[product] += units
    Path("build").mkdir(exist_ok=True)
    Path("build/summary.json").write_text(json.dumps(dict(sorted(totals.items())), indent=2) + "\\n", encoding="utf-8", newline="\\n")


def report():
    totals = json.loads(Path("build/summary.json").read_text(encoding="utf-8"))
    lines = ["# Sales report", "", "| Product | Units |", "| --- | ---: |"]
    for product, units in sorted(totals.items()):
        name = product.replace("\\\\", "\\\\\\\\").replace("|", "\\\\|").replace("\\n", " ").replace("\\r", " ")
        lines.append(f"| {name} | {units} |")
    lines.append(f"| **Total** | **{sum(totals.values())}** |")
    Path("build/report.md").write_text("\\n".join(lines) + "\\n", encoding="utf-8", newline="\\n")


if __name__ == "__main__":
    {"summarize": summarize, "report": report}[sys.argv[1]]()
'''

_WORKFLOW = {
    "$schema": "https://raw.githubusercontent.com/jjlmoya/runledger/main/runledger/workflow.schema.json",
    "tasks": {
        "summarize": {"argv": ["{python}", "tasks.py", "summarize"],
                      "inputs": ["tasks.py", "sales.csv"], "outputs": ["build/summary.json"], "cache": True},
        "report": {"argv": ["{python}", "tasks.py", "report"], "depends_on": ["summarize"],
                   "inputs": ["tasks.py", "build/summary.json"], "outputs": ["build/report.md"], "cache": True},
    }
}

_README = '''# Sales report workflow

This example turns `sales.csv` into a product summary and a Markdown report.
Runledger records each task and reuses results when the declared files and
commands still match.

## Run it

With Runledger installed and your Python environment active, run these commands
from this directory. The tasks use the Python interpreter running Runledger.

```sh
runledger doctor workflow.json
runledger run workflow.json report --explain --language en
runledger run workflow.json report --explain --language en
```

The first run creates `build/summary.json` and `build/report.md`. The second
should report cached tasks. Edit a value in `sales.csv` and run again to see
both tasks update.

## Inspect the results

```sh
runledger history --root .
runledger dashboard --root .
```

The project dashboard is read-only. Use Ctrl+C to stop the server. Edit
`workflow.json` to change the commands, declared files, or dependencies.
'''


def initialize_project(directory: str | Path = ".") -> dict[str, Any]:
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "workflow.json": json.dumps(_WORKFLOW, indent=2) + "\n",
        "tasks.py": _TASKS,
        "sales.csv": "product,units\nNotebook,12\nPencil,20\nNotebook,3\n",
    }
    conflicts = [name for name in files if (root / name).exists() or (root / name).is_symlink()]
    if conflicts:
        raise WorkflowError("Ya existen archivos del ejemplo: " + ", ".join(conflicts))
    preserved = []
    for name, content in ((".gitignore", ".runledger/\nbuild/\n__pycache__/\n"), ("README.md", _README)):
        path = root / name
        if path.exists() or path.is_symlink():
            preserved.append(name)
        else:
            files[name] = content
    created: list[tuple[Path, os.stat_result]] = []
    try:
        for name, content in files.items():
            path = root / name
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                created.append((path, os.fstat(stream.fileno())))
                stream.write(content)
    except OSError:
        for path, identity in reversed(created):
            try:
                current = path.lstat()
                if os.path.samestat(identity, current):
                    path.unlink()
            except OSError:
                pass
        raise
    return {"directory": str(root), "files": list(files), "preserved": preserved}
