"""Create a portable example project without replacing existing files."""

from __future__ import annotations

import json
import os
from importlib.resources import files as package_files
from pathlib import Path
from typing import Any

from .model import Workflow, WorkflowError, _path_key, parse_workflow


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

_RECOVERY_README = '''# Diagnose and resume a failed workflow

This example deliberately sets a limit of 10 units for 12 units of sales.
The collect task succeeds, validation fails and publishing is skipped.

## Run and diagnose

```sh
runledger run workflow.json --keep-going --json
```

The command exits with 1. Copy the run ID from the JSON output, then run

```sh
runledger diagnose ID --markdown --language en
```

Change `maximum_units` in `rules.json` from 10 to 20. Replace `ID` with the
failed run ID and resume

```sh
runledger run workflow.json --resume ID --explain --language en
runledger dashboard --root .
```

Runledger verifies and resumes the collected data, then validates and publishes.
The report appears in `build/report.md`. Press Ctrl+C to stop the read-only dashboard.
'''


def script_task(root: Path, destination: Path, script: str, *, inputs: list[str] | None = None,
                outputs: list[str] | None = None, args: list[str] | None = None,
                input_globs: list[str] | None = None, input_excludes: list[str] | None = None,
                pass_env: list[str] | None = None, track_python_imports: bool = True,
                require_input_globs: bool = False) -> dict[str, Any]:
    """Describe a project-relative Python script as a workflow task."""
    project = Workflow(root, {})
    script_path = project.path(script)
    if not script_path.is_file():
        raise WorkflowError(f"No se encuentra el script de Python: {script}",
                            code="missing_script", english=f"Python script not found: {script}")
    declared_inputs = list(dict.fromkeys([script, *(inputs or [])]))
    declared_outputs = outputs or []
    if any(_path_key(project.path(path)) == _path_key(destination) for path in declared_outputs):
        raise WorkflowError(f"{destination.name} no puede ser una salida de la tarea", code="invalid_output",
                            english=f"{destination.name} cannot be a task output.")
    task = {"argv": ["{python}", "--", script, *(args or [])], "inputs": declared_inputs,
            "outputs": declared_outputs, "cache": bool(declared_outputs)}
    if track_python_imports:
        task["python_imports"] = script
    if require_input_globs:
        task["require_input_globs"] = True
    for key, values in (("input_globs", input_globs), ("input_excludes", input_excludes), ("pass_env", pass_env)):
        if values:
            task[key] = values
    return task


def module_task(root: Path, destination: Path, module: str, **options: Any) -> dict[str, Any]:
    """Describe a local Python module without importing or executing it."""
    parts = module.split(".") if isinstance(module, str) else []
    if not parts or not all(part.isidentifier() for part in parts):
        raise WorkflowError("Nombre de módulo no válido", code="invalid_module",
                            english="Use a dotted Python module name, such as sales.report.")
    project = Workflow(root, {})
    relative = "/".join(parts)
    candidates = []
    for prefix in ("", "src/"):
        for suffix in (".py", "/__main__.py"):
            path = prefix + relative + suffix
            if project.path(path).is_file():
                candidates.append((path, prefix))
    if len(candidates) != 1:
        message = "Python module source not found" if not candidates else "Python module source is ambiguous"
        raise WorkflowError("No se pudo identificar una única fuente del módulo", code="invalid_module",
                            english=f"{message}: {module}.")
    script, prefix = candidates[0]
    if prefix and any(key.upper() == "PYTHONPATH" for key in options.get("pass_env") or []):
        raise WorkflowError("PYTHONPATH ya está configurado para src", code="invalid_module",
                            english="The src layout sets PYTHONPATH=src; remove --pass-env PYTHONPATH.")
    task = script_task(root, destination, script, **options)
    task["argv"] = ["{python}", "-m", module, *(options.get("args") or [])]
    if prefix:
        task["env"] = {"PYTHONPATH": "src"}
    return task


def initialize_script_project(directory: str | Path, script: str | None = None, *, module: str | None = None,
                              inputs: list[str] | None = None,
                              outputs: list[str] | None = None, args: list[str] | None = None,
                              input_globs: list[str] | None = None, input_excludes: list[str] | None = None,
                              pass_env: list[str] | None = None, track_python_imports: bool = True,
                              require_input_globs: bool = False) -> dict[str, Any]:
    """Create a workflow for an existing Python script without modifying project files."""
    root = Path(directory).resolve()
    if not root.is_dir():
        raise WorkflowError(f"El directorio del proyecto no existe: {root}",
                            code="missing_project", english=f"Project directory does not exist: {root}")
    destination = root / "workflow.json"
    if destination.exists() or destination.is_symlink():
        raise WorkflowError("Ya existe workflow.json", code="workflow_exists", english="workflow.json already exists.")
    if (script is None) == (module is None):
        raise WorkflowError("Se requiere un script o módulo", code="invalid_module",
                            english="Specify exactly one Python script or module.")
    options = dict(inputs=inputs, outputs=outputs, args=args, input_globs=input_globs,
                   input_excludes=input_excludes, pass_env=pass_env,
                   track_python_imports=track_python_imports, require_input_globs=require_input_globs)
    task = (module_task(root, destination, module, **options) if module is not None
            else script_task(root, destination, script, **options))
    document = {"$schema": _WORKFLOW["$schema"], "tasks": {"run": task}}
    content = (json.dumps(document, indent=2) + "\n").encode("utf-8")
    parse_workflow(content, destination)
    identity = None
    try:
        with destination.open("xb") as stream:
            identity = os.fstat(stream.fileno())
            stream.write(content)
    except OSError:
        if identity is not None:
            try:
                if os.path.samestat(destination.lstat(), identity):
                    destination.unlink()
            except FileNotFoundError:
                pass
        raise
    return {"directory": str(root), "files": ["workflow.json"], "preserved": []}


def initialize_project(directory: str | Path = ".", *, template: str = "sales") -> dict[str, Any]:
    if template not in ("sales", "failure-recovery"):
        raise WorkflowError(f"Plantilla desconocida: {template}")
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if template == "sales":
        files = {
            "workflow.json": json.dumps(_WORKFLOW, indent=2) + "\n",
            "tasks.py": _TASKS,
            "sales.csv": "product,units\nNotebook,12\nPencil,20\nNotebook,3\n",
        }
        readme = _README
    else:
        source = package_files("runledger").joinpath("templates", "failure-recovery")
        files = {name: source.joinpath(name).read_text(encoding="utf-8")
                 for name in ("workflow.json", "process.py", "rules.json", "sales.csv")}
        readme = _RECOVERY_README
    conflicts = [name for name in files if (root / name).exists() or (root / name).is_symlink()]
    if conflicts:
        raise WorkflowError("Ya existen archivos del ejemplo: " + ", ".join(conflicts))
    preserved = []
    for name, content in ((".gitignore", ".runledger/\nbuild/\n__pycache__/\n"), ("README.md", readme)):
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
