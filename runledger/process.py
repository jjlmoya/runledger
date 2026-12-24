"""Run a task process with a timeout and optional cancellation."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from threading import Event
from typing import IO

from .model import WorkflowError
from .control import Cancellation, RunCancelled
from .executable import resolve_executable



def _stop_process(process: subprocess.Popen, *, group: bool) -> None:
    if group:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            process.poll()
            try:
                os.killpg(process.pid, 0)
            except (ProcessLookupError, PermissionError):
                # The group may have disappeared or become inaccessible after SIGTERM.
                break
            time.sleep(0.05)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        process.wait()
    elif process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_process(argv: tuple[str, ...], *, cwd: Path, env: dict[str, str],
                stdout: IO[bytes], stderr: IO[bytes], timeout: float | None,
                cancelled: Event | Cancellation | None = None) -> int:
    if cancelled is not None and cancelled.is_set():
        raise RunCancelled()
    executable = resolve_executable(cwd, argv[0], env)
    if executable is None:
        raise WorkflowError(f"Ejecutable no encontrado o no ejecutable: {argv[0]}")
    deadline = None if timeout is None else time.monotonic() + timeout
    group = os.name == "posix"
    with subprocess.Popen(argv, executable=str(executable), cwd=cwd, env=env,
                          stdout=stdout, stderr=stderr, shell=False,
                          start_new_session=group) as process:
        completed = False
        try:
            while True:
                if cancelled is not None and cancelled.is_set():
                    raise RunCancelled()
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise subprocess.TimeoutExpired(argv, timeout)
                interval = remaining
                if cancelled is not None:
                    interval = 0.1 if remaining is None else min(0.1, remaining)
                try:
                    code = process.wait(timeout=interval)
                    completed = True
                    return code
                except subprocess.TimeoutExpired:
                    if cancelled is None:
                        raise
        finally:
            if not completed:
                _stop_process(process, group=group)
