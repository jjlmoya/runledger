"""Create a portable example project without replacing existing files."""

from __future__ import annotations

import csv
import json
import os
from importlib.resources import files as package_files
from pathlib import Path
from typing import Any

from .model import Workflow, WorkflowError, _path_key, parse_workflow
from .csv_report import read_columns
from .csv_inspect import resolve_delimiters
from .patterns import expand_patterns, unmatched_patterns, valid_pattern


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

_INVENTORY_README = '''# Reconcile inventory receipts

This example reads CSV receipts under `receipts/`, excludes `receipts/drafts/`
and writes stock totals and a Markdown report under `build/`.

## Run it

With Runledger installed and your Python environment active, run

```sh
runledger doctor workflow.json report --language en
runledger run workflow.json report --explain --language en
runledger run workflow.json report --explain --language en
```

The second run should reuse both results. Add a CSV under `receipts/` with
`warehouse,sku,units` columns, then run again. A file under
`receipts/drafts/` stays excluded. Negative units represent stock leaving a
warehouse.

Inspect `build/report.md` or open the read-only dashboard

```sh
runledger dashboard --root .
```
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
                              require_input_globs: bool = False, dry_run: bool = False) -> dict[str, Any]:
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
    if dry_run:
        return {"directory": str(root), "files": ["workflow.json"], "preserved": [],
                "dry_run": True, "workflow": document}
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


def _check_project_parents(root: Path, path: Path, created: list[Path] | None = None) -> None:
    """Reject linked parents and optionally create missing template directories."""
    parent = root
    for part in path.relative_to(root).parts[:-1]:
        parent = parent / part
        if created is not None and not parent.exists() and not parent.is_symlink():
            try:
                parent.mkdir()
                created.append(parent)
            except FileExistsError:
                pass
        if parent.is_symlink() or parent.resolve() != parent or (parent.exists() and not parent.is_dir()):
            raise WorkflowError(f"Directorio del ejemplo no válido: {parent}", code="invalid_directory",
                                english=f"Invalid template directory: {parent}")


def initialize_csv_project(directory: str | Path, csv_path: str, *, group_by: str | None,
                           sum_column: str | None = None, delimiter: str = "comma",
                           dry_run: bool = False) -> dict[str, Any]:
    """Create a report workflow alongside an existing CSV, without changing the CSV."""
    root = Path(directory).resolve()
    project = Workflow(root, {})
    source = project.path(csv_path)
    if not source.is_file():
        raise WorkflowError(f"No se encuentra el CSV: {csv_path}", code="missing_csv",
                            english=f"CSV file not found: {csv_path}")
    if any(_path_key(source) == _path_key(project.path(name))
           for name in ("build/summary.json", "build/report.md")):
        raise WorkflowError("El CSV coincide con una salida del informe", code="invalid_output",
                            english="The CSV cannot be a generated report output.")
    try:
        delimiter = resolve_delimiters([source], delimiter)
        columns = read_columns(source, delimiter)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        raise WorkflowError(f"No se pudo leer la cabecera del CSV: {exc}", code="invalid_csv",
                            english=f"Could not read the CSV header: {exc}") from exc
    if not group_by or group_by not in columns or (sum_column is not None and sum_column not in columns):
        raise WorkflowError("Selecciona columnas existentes del CSV", code="invalid_csv_columns",
                            english="Select an existing --group-by column and, optionally, --sum-column.")
    if sum_column == group_by:
        raise WorkflowError("Las columnas deben ser distintas", code="invalid_csv_columns",
                            english="The group and sum columns must be different.")
    return _write_csv_project(root, ["summarize", csv_path, group_by], sum_column, delimiter=delimiter, dry_run=dry_run,
                              inputs=["csv_report.py", csv_path])


def initialize_csv_directory(directory: str | Path, csv_directory: str, *, group_by: str | None,
                             sum_column: str | None = None, delimiter: str = "comma",
                             dry_run: bool = False) -> dict[str, Any]:
    """Create a report that tracks CSV files added to or removed from a directory."""
    root = Path(directory).resolve()
    project = Workflow(root, {})
    source = root if csv_directory == "." else project.path(csv_directory)
    if (not source.is_dir() or _path_key(source) != _path_key(root / csv_directory)
            or any(char in csv_directory for char in "*?[]")):
        raise WorkflowError("Directorio CSV no válido", code="invalid_directory",
                            english="Use an existing project-relative CSV directory without links or wildcards.")
    pattern = "*.csv" if csv_directory == "." else f"{csv_directory}/*.csv"
    if not valid_pattern(pattern):
        raise WorkflowError("Patrón CSV no válido", code="unsafe_path", english="Invalid CSV directory.")
    try:
        paths = expand_patterns(project, [pattern])
        if not paths:
            raise ValueError("The CSV directory has no matching files.")
        outputs = {_path_key(project.path(name)) for name in ("build/summary.json", "build/report.md")}
        sources = []
        for path in paths:
            resolved = project.path(path)
            if _path_key(resolved) in outputs:
                raise ValueError(f"{path} points to a generated output.")
            sources.append(resolved)
        delimiter = resolve_delimiters(sources, delimiter)
        for path, resolved in zip(paths, sources):
            columns = read_columns(resolved, delimiter)
            if not group_by or group_by not in columns or (sum_column is not None and sum_column not in columns):
                raise ValueError(f"Select columns present in {path}.")
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        raise WorkflowError(f"No se pudo preparar el directorio CSV: {exc}", code="invalid_csv",
                            english=f"Could not prepare the CSV directory: {exc}") from exc
    if sum_column == group_by:
        raise WorkflowError("Las columnas deben ser distintas", code="invalid_csv_columns",
                            english="The group and sum columns must be different.")
    return _write_csv_project(root, ["summarize-directory", csv_directory, group_by], sum_column, delimiter=delimiter, dry_run=dry_run,
                              inputs=["csv_report.py"], patterns=[pattern])


def initialize_csv_globs(directory: str | Path, patterns: list[str], excludes: list[str], *,
                         group_by: str | None, sum_column: str | None = None,
                         delimiter: str = "comma", dry_run: bool = False) -> dict[str, Any]:
    """Create a CSV report for project-relative patterns, with optional exclusions."""
    root = Path(directory).resolve()
    project = Workflow(root, {})
    if (not patterns or any(not valid_pattern(p) or not p.endswith(".csv") for p in patterns)
            or any(not valid_pattern(p) for p in excludes)):
        raise WorkflowError("Patrones CSV no válidos", code="unsafe_path",
                            english="Use project-relative CSV patterns ending in .csv and valid exclusions.")
    if not group_by or sum_column == group_by:
        raise WorkflowError("Selecciona columnas distintas del CSV", code="invalid_csv_columns",
                            english="Select a --group-by column and an optional different --sum-column.")
    try:
        paths = expand_patterns(project, patterns, excludes)
        if unmatched_patterns(tuple(patterns), paths):
            raise ValueError("Every CSV pattern must match at least one file after exclusions.")
        outputs = {_path_key(project.path(name)) for name in ("build/summary.json", "build/report.md")}
        sources = []
        for path in paths:
            resolved = project.path(path)
            if _path_key(resolved) in outputs:
                raise ValueError(f"{path} points to a generated output.")
            sources.append(resolved)
        delimiter = resolve_delimiters(sources, delimiter)
        for path, resolved in zip(paths, sources):
            columns = read_columns(resolved, delimiter)
            if group_by not in columns or (sum_column is not None and sum_column not in columns):
                raise ValueError(f"Select columns present in {path}.")
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        raise WorkflowError(f"No se pudieron preparar los CSV: {exc}", code="invalid_csv",
                            english=f"Could not prepare the CSV files: {exc}") from exc
    arguments = ["summarize-globs", json.dumps(patterns), json.dumps(excludes), group_by]
    return _write_csv_project(root, arguments, sum_column, delimiter=delimiter, dry_run=dry_run,
                              inputs=["csv_report.py", "runledger_patterns.py"],
                              patterns=patterns, excludes=excludes, include_patterns=True)


def _write_csv_project(root: Path, arguments: list[str], sum_column: str | None, *,
                       inputs: list[str], patterns: list[str] | None = None,
                       excludes: list[str] | None = None, include_patterns: bool = False,
                       delimiter: str = "comma", dry_run: bool = False) -> dict[str, Any]:
    delimiter_args = [] if delimiter == "comma" else ["--delimiter", delimiter]
    argv = ["{python}", "csv_report.py", *delimiter_args, *arguments]
    if sum_column is not None:
        argv.append(sum_column)
    summary = {"argv": argv, "inputs": inputs, "outputs": ["build/summary.json"], "cache": True}
    if patterns is not None:
        summary.update(input_globs=patterns, require_input_globs=True)
    if excludes:
        summary["input_excludes"] = excludes
    document = {"tasks": {
        "summarize": summary,
        "report": {"argv": ["{python}", "csv_report.py", "report"], "depends_on": ["summarize"],
                   "inputs": ["csv_report.py", "build/summary.json"],
                   "outputs": ["build/report.md"], "cache": True},
    }}
    content = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    parse_workflow(content.encode("utf-8"), root / "workflow.json")
    script = package_files("runledger").joinpath("csv_report.py").read_text(encoding="utf-8")
    readme = """# CSV report workflow

This workflow groups your CSV rows and writes a Markdown report to
`build/report.md`. The first run creates `build/summary.json` and the report.
The next run can reuse both results. Edit the CSV and run again to rebuild.
The workflow writes `build/summary.json` and `build/report.md` on each rebuild.

```sh
runledger doctor workflow.json --language en
runledger run workflow.json report --explain --language en
runledger run workflow.json report --explain --language en
```

Edit `csv_report.py` to customize the report and `workflow.json` to change
the input, grouping or sum column. CSV files must use UTF-8 and a header row.
"""
    files = {"workflow.json": content, "csv_report.py": script}
    if include_patterns:
        files["runledger_patterns.py"] = package_files("runledger").joinpath("path_patterns.py").read_text(encoding="utf-8")
        readme += "\nThe workflow tracks `runledger_patterns.py`, which matches CSV paths and exclusions.\n"
    return _write_project_files(root, files, readme, dry_run=dry_run)


def initialize_project(directory: str | Path = ".", *, template: str = "sales",
                       dry_run: bool = False) -> dict[str, Any]:
    if template not in ("sales", "failure-recovery", "inventory"):
        raise WorkflowError(f"Plantilla desconocida: {template}")
    root = Path(directory).resolve()
    if dry_run:
        ancestor = root
        while not ancestor.exists() and ancestor != ancestor.parent:
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise WorkflowError(f"El directorio del proyecto no es válido: {root}", code="invalid_directory",
                                english=f"Invalid project directory: {root}")
    else:
        root.mkdir(parents=True, exist_ok=True)
    if template == "sales":
        files = {
            "workflow.json": json.dumps(_WORKFLOW, indent=2) + "\n",
            "tasks.py": _TASKS,
            "sales.csv": "product,units\nNotebook,12\nPencil,20\nNotebook,3\n",
        }
        readme = _README
    elif template == "failure-recovery":
        source = package_files("runledger").joinpath("templates", "failure-recovery")
        files = {name: source.joinpath(name).read_text(encoding="utf-8")
                 for name in ("workflow.json", "process.py", "rules.json", "sales.csv")}
        readme = _RECOVERY_README
    else:
        source = package_files("runledger").joinpath("templates", "inventory")
        names = ("workflow.json", "inventory.py", "receipts/day-01.csv", "receipts/day-02.csv",
                 "receipts/drafts/unapproved.csv")
        files = {name: source.joinpath(*name.split("/")).read_text(encoding="utf-8") for name in names}
        readme = _INVENTORY_README
    return _write_project_files(root, files, readme, dry_run=dry_run)


def _write_project_files(root: Path, files: dict[str, str], readme: str, *, dry_run: bool = False) -> dict[str, Any]:
    for name in files:
        _check_project_parents(root, root / name)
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
    if dry_run:
        return {"directory": str(root), "files": list(files), "preserved": preserved,
                "dry_run": True, "workflow": json.loads(files["workflow.json"])}
    created: list[tuple[Path, os.stat_result]] = []
    created_dirs: list[Path] = []
    try:
        for name, content in files.items():
            path = root / name
            _check_project_parents(root, path, created_dirs)
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                created.append((path, os.fstat(stream.fileno())))
                stream.write(content)
    except (OSError, WorkflowError):
        for path, identity in reversed(created):
            try:
                current = path.lstat()
                if os.path.samestat(identity, current):
                    path.unlink()
            except OSError:
                pass
        for path in reversed(created_dirs):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    return {"directory": str(root), "files": list(files), "preserved": preserved}
