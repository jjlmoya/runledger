"""Read output streams saved for an individual task run."""

from __future__ import annotations

from pathlib import Path
import re
import time
from typing import Any, Iterator

from .model import WorkflowError
from .storage import show_run, storage_path


_STREAMS = ("stdout", "stderr")


def attempt_log_ranges(task: dict[str, Any], number: int) -> dict[str, tuple[int, int]]:
    """Return recorded byte ranges for one attempt, rejecting incomplete metadata."""
    attempts = task.get("attempts")
    if type(number) is not int or not 1 <= number <= 11 or not isinstance(attempts, list):
        raise WorkflowError("No hay registros para ese intento")
    matches = [item for item in attempts if isinstance(item, dict) and type(item.get("number")) is int
               and item["number"] == number]
    if len(matches) != 1 or not isinstance(matches[0].get("log_ranges"), dict):
        raise WorkflowError("No hay registros para ese intento")
    ranges = matches[0]["log_ranges"]
    if set(ranges) != set(_STREAMS) or any(
        not isinstance(value, list) or len(value) != 2 or any(type(n) is not int for n in value)
        or not 0 <= value[0] <= value[1] for value in ranges.values()
    ):
        raise WorkflowError("Los rangos del intento no son válidos")
    return {name: (ranges[name][0], ranges[name][1]) for name in _STREAMS}


def validate_attempt_ranges(task: dict[str, Any], sizes: dict[str, int]) -> None:
    """Check recorded attempt slices against each other and available log sizes."""
    if "attempts" not in task:
        return
    attempts = task["attempts"]
    if not isinstance(attempts, list) or len(attempts) > 11 or any(not isinstance(a, dict) for a in attempts):
        raise WorkflowError("Los intentos registrados no son válidos")
    if not any("log_ranges" in attempt for attempt in attempts):
        return  # Older records may not have byte ranges.
    if set(sizes) != set(_STREAMS):
        raise WorkflowError("Faltan registros de salida para los intentos")
    ends = dict.fromkeys(_STREAMS, 0)
    for number, attempt in enumerate(attempts, 1):
        if type(attempt.get("number")) is not int or attempt["number"] != number:
            raise WorkflowError("La secuencia de intentos no es válida")
        ranges = attempt_log_ranges(task, number)
        for stream, (start, end) in ranges.items():
            if start < ends[stream] or end > sizes[stream]:
                raise WorkflowError("Los rangos de salida de los intentos no coinciden con los registros")
            ends[stream] = end


def task_log_paths(
    identifier: str,
    task_name: str,
    root: str | Path = ".",
    stream: str = "both",
) -> tuple[dict[str, Any], list[tuple[str, Path]]]:
    """Return safe paths for the selected streams of one recorded task."""
    if stream not in ("both", *_STREAMS):
        raise WorkflowError("El flujo debe ser stdout, stderr o both")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", task_name):
        raise WorkflowError(f"Nombre de tarea no válido: {task_name!r}")
    record = show_run(identifier, root)
    matches = [task for task in record["tasks"] if task["name"] == task_name]
    if not matches:
        raise WorkflowError(f"Tarea desconocida en la ejecución: {task_name}")
    if len(matches) > 1:
        raise WorkflowError(f"Nombre de tarea ambiguo en el registro: {task_name}")
    task = matches[0]
    recorded_streams = set(_STREAMS).intersection(task)
    if recorded_streams and recorded_streams != set(_STREAMS):
        raise WorkflowError(f"Los registros de salida de {task_name} están incompletos")

    storage = storage_path(Path(root))
    runs = storage / "runs"
    run_dir = runs / record["id"]
    try:
        runs_root = runs.resolve(strict=True)
        resolved_run = run_dir.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise WorkflowError("No se pudo acceder al directorio de registros") from exc
    if run_dir.is_symlink() or not resolved_run.is_relative_to(runs_root):
        raise WorkflowError("El directorio de registros de la ejecución no es válido")
    selected = _STREAMS if stream == "both" else (stream,)
    paths = []
    for name in selected:
        expected = f"{task_name}.{name}"
        path = run_dir / expected
        if name not in task:
            # Running records are persisted before the process opens its streams.
            if task["status"] != "running" or not (path.exists() or path.is_symlink()):
                continue
        elif task[name] != expected:
            raise WorkflowError(f"La ruta del registro {name} no es válida")
        if path.is_symlink():
            raise WorkflowError(f"El registro {name} no puede ser un enlace simbólico")
        try:
            resolved_path = path.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise WorkflowError(f"Falta el registro {name}; ejecuta audit para revisar el estado") from exc
        if not resolved_path.is_relative_to(resolved_run):
            raise WorkflowError(f"El registro {name} sale del directorio de la ejecución")
        if not resolved_path.is_file():
            raise WorkflowError(f"Falta el registro {name}; ejecuta audit para revisar el estado")
        paths.append((name, resolved_path))
    return task, paths


def follow_task_log(identifier: str, task_name: str, root: str | Path, stream: str) -> Iterator[bytes]:
    """Yield newly written bytes until the task finishes or the caller stops reading."""
    if stream not in _STREAMS:
        raise WorkflowError("Para seguir la salida elige stdout o stderr")
    run_id = show_run(identifier, root)["id"]
    offset = 0
    while True:
        task, paths = task_log_paths(run_id, task_name, root, stream)
        if paths:
            with paths[0][1].open("rb") as source:
                size = source.seek(0, 2)
                if size < offset:
                    offset = 0
                source.seek(offset)
                remaining = size - offset
                while remaining:
                    chunk = source.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    offset += len(chunk)
                    remaining -= len(chunk)
                    yield chunk
        if task["status"] != "running":
            return
        time.sleep(0.25)
