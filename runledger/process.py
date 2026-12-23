"""Run a task process with a timeout and optional cancellation."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from threading import Event
from typing import IO

from .model import WorkflowError
from .executable import resolve_executable


def run_process(argv: tuple[str, ...], *, cwd: Path, env: dict[str, str],
                stdout: IO[bytes], stderr: IO[bytes], timeout: float | None,
                cancelled: Event | None = None) -> int:
    if cancelled is not None and cancelled.is_set():
        raise WorkflowError("Ejecución cancelada")
    executable = resolve_executable(cwd, argv[0], env)
    if executable is None:
        raise WorkflowError(f"Ejecutable no encontrado o no ejecutable: {argv[0]}")
    deadline = None if timeout is None else time.monotonic() + timeout
    with subprocess.Popen(argv, executable=str(executable), cwd=cwd, env=env,
                          stdout=stdout, stderr=stderr, shell=False) as process:
        try:
            while True:
                if cancelled is not None and cancelled.is_set():
                    raise WorkflowError("Ejecución cancelada")
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise subprocess.TimeoutExpired(argv, timeout)
                interval = remaining
                if cancelled is not None:
                    interval = 0.1 if remaining is None else min(0.1, remaining)
                try:
                    return process.wait(timeout=interval)
                except subprocess.TimeoutExpired:
                    if cancelled is None:
                        raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
