"""Explain recorded task failures and dependency blocking without running commands."""

from __future__ import annotations

import re
from typing import Any

from .attempts import display_attempts
from .control import interruption_description
from .executable import executable_label
from .model import WorkflowError, is_local_path
from .patterns import valid_pattern
from .storage import show_run

_KINDS = {"task_deadline", "timeout", "snapshot_changed", "exit_code", "os_error", "task_error",
          "missing_environment", "unavailable_file", "unavailable_executable", "unavailable_working_directory", "unmatched_input_globs"}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def _failure_kind(task: dict[str, Any]) -> str:
    kind = task.get("failure_kind")
    if isinstance(kind, str) and kind in _KINDS:
        return kind
    # Older records may only have an exit code or retry attempt metadata.
    if type(task.get("returncode")) is int and task["returncode"] != 0:
        return "exit_code"
    attempts = display_attempts(task.get("attempts"))
    if attempts and attempts[-1]["status"] == "timeout":
        return "timeout"
    return "unknown"


def _failure_details(task: dict[str, Any], kind: str) -> dict[str, Any]:
    """Expose local identifiers only, never raw exception text or environment values."""
    details = task.get("failure_details")
    details = details if isinstance(details, dict) else {}
    if kind == "unmatched_input_globs":
        patterns = details.get("patterns")
        if isinstance(patterns, list):
            valid = [pattern for pattern in patterns if is_local_path(pattern) and valid_pattern(pattern)]
            return {"patterns": valid} if valid else {}
    if kind == "unavailable_working_directory" and details.get("directory_status") in ("missing", "not_directory"):
        result = {"directory_status": details["directory_status"]}
        if is_local_path(details.get("directory")):
            result["directory"] = details["directory"]
        return result
    if kind == "unavailable_executable":
        name = details.get("executable")
        if isinstance(name, str) and executable_label(name) == name:
            return {"executable": name}
    if kind == "missing_environment":
        names = details.get("variables")
        if isinstance(names, list):
            valid = [name for name in names if isinstance(name, str)
                     and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,255}", name)]
            return {"variables": valid} if valid else {}
    if kind == "unavailable_file":
        files = details.get("files")
        if isinstance(files, list):
            valid = []
            for item in files:
                if not isinstance(item, dict):
                    continue
                path, code = item.get("path"), item.get("code")
                if is_local_path(path) and code in ("input_missing", "input_not_file"):
                    valid.append({"path": path, "code": code})
            return {"files": valid} if valid else {}
    if kind == "snapshot_changed":
        fields = task.get("snapshot_changes")
        allowed = {"root", "platform", "task", "argv", "env", "executable", "cwd", "resolved_cwd",
                   "inputs", "input_modes", "input_links", "python_imports", "python_inputs", "python_roots", "input_globs", "glob_inputs", "input_excludes", "require_input_globs", "outputs",
                   "timeout", "resources", "total_timeout", "retries", "retry_delay", "retry_codes", "dependencies"}
        result = {}
        if isinstance(fields, list):
            valid = [field for field in fields if isinstance(field, str) and field in allowed]
            if valid:
                result["fields"] = valid
        paths = task.get("snapshot_paths")
        if isinstance(paths, list):
            valid_paths = [path for path in paths if is_local_path(path)]
            if valid_paths:
                result["paths"] = valid_paths
        dependencies = task.get("snapshot_dependencies")
        if isinstance(dependencies, dict):
            valid_dependencies = {}
            for name, files in dependencies.items():
                if isinstance(name, str) and _NAME.fullmatch(name) and isinstance(files, list):
                    valid_files = [path for path in files if is_local_path(path)]
                    if valid_files:
                        valid_dependencies[name] = valid_files
            if valid_dependencies:
                result["dependencies"] = valid_dependencies
        return result
    return {}


def diagnose_record(record: dict[str, Any]) -> dict[str, Any]:
    """Return only recorded failure metadata, excluding commands, errors and logs."""
    tasks = record["tasks"]
    names = [task["name"] for task in tasks]
    planned = record.get("planned_tasks")
    has_plan = isinstance(planned, list) and all(isinstance(n, str) for n in planned)
    if not has_plan:
        planned = names
    if (any(not _NAME.fullmatch(n) for n in [*names, *planned])
            or len(set(names)) != len(names) or len(set(planned)) != len(planned)
            or not set(names).issubset(planned)):
        raise WorkflowError("El plan o los nombres de tareas registrados no son válidos")
    by_name = {task["name"]: task for task in tasks}
    position = {name: index for index, name in enumerate(planned)}
    planned_set = set(planned)
    # Planned tasks are normally topologically ordered, so later traversals
    # can reuse earlier results while retaining the cycle checks for old records.
    cause_cache: dict[str, tuple[list[str], bool]] = {}
    prerequisite_cache: dict[str, tuple[list[str], bool]] = {}

    def ordered(names: set[str]) -> list[str]:
        return sorted(names, key=position.__getitem__)

    def causes(name: str) -> tuple[list[str], bool]:
        # Follow only explicit blocked_by links. A missing link or cycle leaves
        # the explanation incomplete, even if another branch has a known cause.
        if name in cause_cache:
            return cause_cache[name]
        found, visiting, finished = set(), set(), set()
        stack = [(name, False)]
        unresolved = False
        while stack:
            current, leaving = stack.pop()
            if leaving:
                visiting.remove(current)
                finished.add(current)
                continue
            if current in visiting:
                unresolved = True
                continue
            if current in finished:
                continue
            if current in cause_cache:
                linked, incomplete = cause_cache[current]
                found.update(linked)
                unresolved |= incomplete
                finished.add(current)
                continue
            task = by_name.get(current)
            if task is None:
                unresolved = True
            elif task["status"] in ("failed", "interrupted"):
                found.add(current)
            elif task["status"] == "skipped":
                blocked = task.get("blocked_by")
                if not isinstance(blocked, list) or not blocked:
                    unresolved = True
                    continue
                visiting.add(current)
                stack.append((current, True))
                for dep in reversed(blocked):
                    if isinstance(dep, str) and _NAME.fullmatch(dep):
                        stack.append((dep, False))
                    else:
                        unresolved = True
            else:
                unresolved = True
        cause_cache[name] = ordered(found), unresolved
        return cause_cache[name]

    def prerequisite_failures(name: str) -> tuple[list[str], bool]:
        # A task without a result has no blocked_by record. Walk the recorded
        # plan separately so these observations are never presented as a skip.
        if name in prerequisite_cache:
            return prerequisite_cache[name]
        graph = record["task_dependencies"]
        found, visiting, finished = set(), set(), set()
        stack = [(name, False)]
        unresolved = False
        while stack:
            current, leaving = stack.pop()
            if leaving:
                visiting.remove(current)
                finished.add(current)
                continue
            if current in visiting or current not in planned_set:
                unresolved = True
                continue
            if current in finished:
                continue
            if current in prerequisite_cache:
                linked, incomplete = prerequisite_cache[current]
                found.update(linked)
                unresolved |= incomplete
                finished.add(current)
                continue
            task = by_name.get(current)
            if task:
                if task["status"] in ("failed", "interrupted"):
                    found.add(current)
                elif task["status"] == "skipped":
                    linked, incomplete = causes(current)
                    found.update(linked)
                    unresolved |= incomplete
                elif task["status"] not in ("succeeded", "cached", "restored", "resumed"):
                    unresolved = True
                finished.add(current)
                continue
            dependencies = graph.get(current)
            if not isinstance(dependencies, list):
                unresolved = True
                continue
            visiting.add(current)
            stack.append((current, True))
            for dep in reversed(dependencies):
                if isinstance(dep, str) and _NAME.fullmatch(dep):
                    stack.append((dep, False))
                else:
                    unresolved = True
        prerequisite_cache[name] = ordered(found), unresolved
        return prerequisite_cache[name]

    issues = []
    for name in planned:
        task = by_name.get(name)
        status = task["status"] if task else "not_recorded"
        if status in ("succeeded", "cached", "restored", "resumed"):
            continue
        item = {"name": name, "status": status}
        if status == "failed":
            item["failure_kind"] = _failure_kind(task)
            code = task.get("returncode")
            item["returncode"] = code if type(code) is int and -(2 ** 31) <= code < 2 ** 32 else None
            details = _failure_details(task, item["failure_kind"])
            if details:
                item["details"] = details
        if status in ("failed", "interrupted", "skipped"):
            item["causes"], item["causes_unresolved"] = causes(name)
        if status == "not_recorded" and has_plan and isinstance(record.get("task_dependencies"), dict):
            item["prerequisite_failures"], item["prerequisites_unresolved"] = prerequisite_failures(name)
        issues.append(item)
    result = {"version": 1, "run_id": record["id"], "status": record["status"],
              "plan_recorded": has_plan, "issues": issues}
    reason = record.get("interruption") if record["status"] == "interrupted" else None
    if interruption_description(reason, "en"):
        result["interruption"] = reason
        local = []
        if reason == "outputs_changed" and isinstance(record.get("changed_outputs"), dict):
            local = [{"name": name, "paths": paths} for name, paths in record["changed_outputs"].items()]
        elif reason == "fingerprint_unverified" and isinstance(record.get("fingerprint_checks"), list):
            local = record["fingerprint_checks"]
        tasks = []
        for item in local:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not _NAME.fullmatch(item["name"]):
                continue
            paths = item.get("paths") if isinstance(item.get("paths"), list) else []
            task = {"name": item["name"], "paths": [path for path in paths if is_local_path(path)]}
            if reason == "fingerprint_unverified" and item.get("reason") == "required_input_globs_missing":
                task["reason"] = "required_input_globs_missing"
                task.update(_failure_details({"failure_details": {"patterns": item.get("patterns")}}, "unmatched_input_globs"))
            if reason == "fingerprint_unverified" and item.get("reason") == "missing_environment":
                task["reason"] = "missing_environment"
                variables = _failure_details({"failure_details": {"variables": item.get("variables")}}, "missing_environment")
                if variables:
                    task.update(variables)
            if reason == "fingerprint_unverified" and item.get("reason") in ("dependency_changed", "dependency_unverifiable"):
                task["reason"] = item["reason"]
                dependencies = item.get("dependencies")
                if isinstance(dependencies, list):
                    valid = [name for name in dependencies if isinstance(name, str) and _NAME.fullmatch(name)]
                    if valid:
                        task["dependencies"] = valid
            if reason == "fingerprint_unverified" and item.get("reason") == "snapshot_unavailable":
                files = _failure_details({"failure_details": {"files": item.get("files")}}, "unavailable_file")
                if files:
                    task.update(files)
            if reason == "fingerprint_unverified" and item.get("reason") == "working_directory_unavailable":
                task["reason"] = "working_directory_unavailable"
                if item.get("directory_status") in ("missing", "not_directory"):
                    task["directory_status"] = item["directory_status"]
                if is_local_path(item.get("directory")):
                    task["directory"] = item["directory"]
            if reason == "fingerprint_unverified" and (item.get("reason") == "unavailable_executable" or item.get("executable_unavailable") is True):
                task["executable_unavailable"] = True
                if item.get("reason") == "unavailable_executable":
                    task["reason"] = "unavailable_executable"
                executable = item.get("executable")
                if isinstance(executable, str) and executable_label(executable) == executable:
                    task["executable"] = executable
            tasks.append(task)
        if tasks:
            result["interruption_tasks"] = tasks
    return result


def diagnose_run(identifier: str, root: str = ".") -> dict[str, Any]:
    return diagnose_record(show_run(identifier, root))


_LABELS = {
    "title": ("Diagnóstico de Runledger", "Runledger failure diagnosis"),
    "empty": ("Sin incidencias registradas.", "No recorded issues."),
    "name": ("Tarea", "Task"), "status": ("Estado", "Status"),
    "cause": ("Causa", "Cause"), "causes": ("Causas", "Causes"),
    "code": ("Código de salida", "Exit code"), "incomplete": ("Enlaces incompletos", "Incomplete links"),
    "failed": ("Fallida", "Failed"), "interrupted": ("Interrumpida", "Interrupted"),
    "skipped": ("Omitida", "Skipped"), "running": ("En curso", "Running"),
    "not_recorded": ("Sin registro", "Not recorded"),
    "prerequisites": ("Requisitos previos fallidos o interrumpidos", "Failed or interrupted prerequisites"),
    "task_deadline": ("Tiempo total agotado", "Total task time limit reached"),
    "timeout": ("Tiempo límite agotado", "Task time limit reached"),
    "snapshot_changed": ("Entradas modificadas", "Inputs changed"),
    "exit_code": ("Comando fallido", "Command failed"),
    "os_error": ("Error del sistema", "System error"), "task_error": ("Error de tarea", "Task error"),
    "missing_environment": ("Entorno ausente", "Missing environment"),
    "unavailable_executable": ("Ejecutable no disponible", "Executable unavailable"),
    "unavailable_file": ("Archivo no disponible", "File unavailable"),
    "unmatched_input_globs": ("Patrones sin archivos", "Input patterns matched no files"),
    "unavailable_working_directory": ("Directorio de trabajo no disponible", "Working directory unavailable"),
    "unknown": ("Desconocida", "Unknown"),
}

_CHECKS = {
    "missing_environment": ("Comprueba las variables declaradas en pass_env.", "Check the task's pass_env variables."),
    "unavailable_working_directory": ("Comprueba que cwd exista y sea un directorio.", "Check that cwd exists and is a directory."),
    "unavailable_executable": ("Comprueba el ejecutable y el PATH de la tarea.", "Check the executable and the task's PATH."),
    "unavailable_file": ("Comprueba las rutas de entrada de la tarea.", "Check the task's input file paths."),
    "unmatched_input_globs": ("Comprueba los patrones de entrada y sus exclusiones.", "Check the input patterns and exclusions."),
    "snapshot_changed": ("Comprueba si las entradas cambiaron durante la tarea.", "Check whether inputs changed during the task."),
    "timeout": ("Revisa el límite de tiempo de la tarea.", "Review the task time limit."),
    "task_deadline": ("Revisa el límite total de la tarea y sus reintentos.", "Review the total task time limit and retries."),
    "exit_code": ("Consulta stderr de la tarea localmente para investigar el código de salida.", "Inspect the task's stderr locally to investigate the exit code."),
    "os_error": ("Consulta el diagnóstico local para investigar el error del sistema.", "Inspect the local diagnosis for the system error."),
    "task_error": ("Consulta el diagnóstico local y los registros de la tarea.", "Inspect the local diagnosis and task logs."),
    "run_timeout": ("Revisa el límite global de ejecución.", "Review the overall run time limit."),
    "cancel_requested": ("Comprueba si es seguro reanudar las tareas pendientes.", "Check whether it is safe to resume the remaining tasks."),
    "abandoned_run": ("Comprueba el estado local antes de recuperar la ejecución abandonada.", "Check local state before recovering the abandoned run."),
    "workflow_changed": ("Revisa el archivo del flujo y vuelve a planificar la ejecución.", "Review the workflow file and plan the run again."),
    "outputs_changed": ("Comprueba las salidas modificadas antes de repetir la ejecución.", "Check changed outputs before repeating the run."),
    "fingerprint_unverified": ("Revisa las entradas y dependencias con el diagnóstico local.", "Review inputs and dependencies with the local diagnosis."),
}


def diagnosis_rows(result: dict[str, Any], *, language: str = "es") -> list[tuple[str, str, str]]:
    """Return shareable task names, statuses and causes for report renderers."""
    if language not in ("es", "en"):
        raise ValueError("Unsupported diagnosis language")

    def label(key: str) -> str:
        return _LABELS.get(key, _LABELS["unknown"])[language == "en"]

    rows = []
    for issue in result["issues"]:
        name = issue["name"]
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise WorkflowError("Nombre de tarea no válido")
        detail = label(issue.get("failure_kind", "unknown")) if issue["status"] == "failed" else "—"
        if type(issue.get("returncode")) is int:
            detail += f" · {label('code')} {issue['returncode']}"
        if issue["status"] == "skipped":
            causes = issue.get("causes", [])
            if any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in causes):
                raise WorkflowError("Nombre de tarea no válido")
            detail = f"{label('causes')} " + (", ".join(causes) or "—")
            if issue.get("causes_unresolved"):
                detail += f" · {label('incomplete')}"
        if issue["status"] == "not_recorded" and "prerequisite_failures" in issue:
            failures = issue["prerequisite_failures"]
            if any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in failures):
                raise WorkflowError("Nombre de tarea no válido")
            if failures or issue.get("prerequisites_unresolved"):
                detail = f"{label('prerequisites')} " + (", ".join(failures) or "—")
                if issue.get("prerequisites_unresolved"):
                    detail += f" · {label('incomplete')}"
        rows.append((name, label(issue["status"]), detail))
    return rows


def suggested_checks(result: dict[str, Any], *, language: str = "es") -> list[str]:
    """Return localized, static suggestions without local diagnostic details."""
    if language not in ("es", "en"):
        raise ValueError("Unsupported diagnosis language")
    kinds = [result.get("interruption"), *(issue.get("failure_kind") for issue in result["issues"]
                                         if issue.get("status") == "failed")]
    checks = dict.fromkeys(key for key in kinds if isinstance(key, str) and key in _CHECKS)
    return [_CHECKS[key][language == "en"] for key in checks]


def render_diagnosis(result: dict[str, Any], *, language: str = "es") -> str:
    """Render a diagnosis without including command arguments or console output."""
    rows = diagnosis_rows(result, language=language)

    def label(key: str) -> str:
        return _LABELS.get(key, _LABELS["unknown"])[language == "en"]

    lines = [f"## {label('title')}", ""]
    interruption = interruption_description(result.get("interruption"), language)
    if interruption:
        lines.extend([("Run interruption" if language == "en" else "Motivo de interrupción") + " · " + interruption, ""])
    if not rows:
        if not interruption:
            lines.append(label("empty"))
    else:
        lines.extend([f"| {label('name')} | {label('status')} | {label('cause')} |", "| --- | --- | --- |"])
        for name, status, detail in rows:
            lines.append(f"| `{name}` | {status} | {detail} |")
    checks = suggested_checks(result, language=language)
    if checks:
        lines.extend(["", "### " + ("Suggested checks" if language == "en" else "Comprobaciones sugeridas"), ""])
        for check in checks:
            lines.append("- " + check)
    return "\n".join(lines) + "\n"


def render_diagnosis_text(result: dict[str, Any]) -> str:
    """Render the local diagnosis in English, including safe diagnostic details."""
    def label(key: str) -> str:
        return _LABELS.get(key, _LABELS["unknown"])[1]

    def details_lines(details: dict[str, Any], *, path_title: str = "Changed inputs") -> list[str]:
        lines = []
        for key, title in (("variables", "Missing variables"), ("paths", path_title),
                           ("patterns", "Unmatched patterns"), ("dependencies", "Dependencies")):
            value = details.get(key)
            if isinstance(value, list) and value:
                lines.append("      " + title + ": " + ", ".join(value))
            elif key == "dependencies" and isinstance(value, dict):
                for name, paths in value.items():
                    lines.append("      Changed dependency " + name + ": " + ", ".join(paths))
        if details.get("directory_status") in ("missing", "not_directory"):
            title = "Missing working directory" if details["directory_status"] == "missing" else "Not a working directory"
            lines.append("      " + title + (": " + details["directory"] if details.get("directory") else ""))
        if details.get("executable"):
            lines.append("      Executable: " + details["executable"])
        if details.get("patterns"):
            lines.append("      Unmatched patterns: " + ", ".join(details["patterns"]))
        for file in details.get("files", []):
            title = "Missing file" if file["code"] == "input_missing" else "Not a file"
            lines.append("      " + title + ": " + file["path"])
        if details.get("fields"):
            lines.append("      Changed fields: " + ", ".join(details["fields"]))
        return lines

    lines = [f"Run {result['run_id']}: {result['status']}"]
    interruption = interruption_description(result.get("interruption"), "en")
    if interruption:
        lines.append("  Run interruption: " + interruption)
        for task in result.get("interruption_tasks", []):
            lines.append("    " + task["name"])
            lines.extend(details_lines(task, path_title="Changed outputs" if result.get("interruption") == "outputs_changed"
                                       else "Changed inputs"))
            if task.get("reason") in ("dependency_changed", "dependency_unverifiable"):
                lines.append("      Dependency changed" if task["reason"] == "dependency_changed" else "Dependency could not be verified")
            elif task.get("reason") == "required_input_globs_missing":
                lines.append("      Required input patterns matched no files")
            elif task.get("reason") == "unavailable_executable" or task.get("executable_unavailable"):
                lines.append("      Executable unavailable")
    if not result["issues"] and not interruption:
        lines.append("No recorded issues.")
    advice = {
        "missing_environment": "Check the task's pass_env variables.",
        "unavailable_working_directory": "Check that cwd exists and is a directory.",
        "unavailable_executable": "Check the executable and the task's PATH.",
        "unavailable_file": "Check the input file paths.",
        "unmatched_input_globs": "Check the input patterns and exclusions.",
        "snapshot_changed": "Check which inputs changed during the task.",
        "timeout": "Review the task time limit.",
        "task_deadline": "Review the total task time limit and retries.",
    }
    for issue in result["issues"]:
        status = issue["status"]
        detail = label(issue.get("failure_kind", "unknown")) if status == "failed" else ""
        if issue.get("returncode") is not None:
            detail += f" (exit {issue['returncode']})"
        if status == "skipped":
            detail = "Causes: " + (", ".join(issue["causes"]) or "—")
            if issue["causes_unresolved"]:
                detail += " (incomplete)"
        if status == "not_recorded" and "prerequisite_failures" in issue:
            failures = issue["prerequisite_failures"]
            if failures or issue["prerequisites_unresolved"]:
                detail = "Failed or interrupted prerequisites: " + (", ".join(failures) or "—")
                if issue["prerequisites_unresolved"]:
                    detail += " (incomplete)"
        lines.append(f"  {issue['name']}: {label(status)}" + (f" · {detail}" if detail else ""))
        if status == "failed":
            lines.extend(details_lines(issue.get("details", {})))
            if issue.get("failure_kind") in advice:
                lines.append("    " + advice[issue["failure_kind"]])
            lines.append(f"    runledger logs {result['run_id']} {issue['name']} --stream stderr")
    return "\n".join(lines) + "\n"
