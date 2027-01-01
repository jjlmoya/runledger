"""Command-line interface for Runledger."""

from __future__ import annotations

import sys

if sys.version_info < (3, 11):
    print("Runledger requires Python 3.11 or newer. Use python3.11 or a newer interpreter.", file=sys.stderr)
    raise SystemExit(2)

import argparse
import csv
import errno
import json
import math
import os
from importlib.resources import files
from pathlib import Path

from . import __version__
from .audit import audit_state
from .attempts import display_attempts
from .bundle import bundle_graph, bundle_timing, bundle_trace, diagnose_bundle, export_bundle, inspect_bundle, report_bundle, unpack_bundle, verify_bundle
from .cache import validate_forced_tasks
from .cache_retention import prune_cache
from .ci_scaffold import initialize_github_actions
from .compare import changed_tasks_only, compare_bundle_timing, compare_bundles, compare_runs
from .control import cancel_run, interruption_description
from .csv_inspect import inspect_csv, resolve_delimiters
from .csv_report import DELIMITERS, render_report as render_csv_report, summarize_data
from .doctor import inspect_prerequisites
from .diagnose import diagnose_run, render_diagnosis, render_diagnosis_text
from .engine import run_workflow, validate_run_timeout
from .events import make_event, run_journal
from .explain import explain_workflow
from .graph import render_dot, render_mermaid
from .html_report import render_html_report
from .junit import render_junit
from .cli_help import help_text
from .impact import analyze_impact, git_changed_paths, select_affected
from .logs import attempt_log_ranges, follow_task_log, task_log_paths
from .locks import inspect_lock
from .storage import query_history, show_run
from .model import WorkflowError, load_workflow
from .pins import list_pins, set_pin
from .maintenance import prune_artifacts
from .preview import preview_workflow
from .report import render_comparison, render_report, render_stats, render_workflow_diff
from .recovery import recover_run
from .retention import prune_runs
from .prune_recovery import recover_prune
from .resume import load_candidates
from .run_summary import render_run_summary
from .scaffold import (initialize_csv_directory, initialize_csv_globs, initialize_csv_project, initialize_project,
                       initialize_script_project)
from .schedule import estimate_scaling, estimate_schedule, plan_schedule
from .stats import run_stats
from .timing import budget_exit_code, run_timing
from .timeline import render_timeline, run_timeline, timeline_trace
from .verify import verify_run
from .watch import watch_workflow
from .validation import english_message, validate_workflow, workflow_diagnostic
from .workflow_diff import compare_workflows, workflow_from_git
from .workflow_edit import add_script_task, remove_task, rename_task, update_task


def _print_fingerprint_details(task: dict) -> None:
    if task.get("patterns"):
        print("      Patrones sin archivos: " + ", ".join(task["patterns"]))
    if task.get("files"):
        for item in task["files"]:
            print("      " + ("Archivo ausente" if item["code"] == "input_missing" else "No es un archivo") + ": " + item["path"])
    elif task.get("paths"):
        print("      Entradas: " + ", ".join(task["paths"]))
    if task.get("directory_status") in ("missing", "not_directory"):
        label = "Directorio de trabajo ausente" if task["directory_status"] == "missing" else "Directorio de trabajo no válido"
        print("      " + label + (": " + task["directory"] if task.get("directory") else ""))
    if task.get("reason") == "unavailable_executable" or task.get("executable_unavailable"):
        print("      Ejecutable no disponible" + (": " + task["executable"] if task.get("executable") else ""))
    if task.get("variables"):
        print("      Variables ausentes: " + ", ".join(task["variables"]))
    if task.get("dependencies"):
        print("      Dependencias: " + ", ".join(task["dependencies"]))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="runledger", description=help_text("Ejecuta y registra flujos locales."))
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("init", help=help_text("Crear un flujo de ejemplo sin sobrescribir archivos"))
    sub.add_argument("directory", nargs="?", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--dry-run", action="store_true", help=help_text("Previsualizar sin modificar el flujo"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del resumen de creación"))
    source = sub.add_mutually_exclusive_group()
    source.add_argument("--template", choices=("sales", "failure-recovery", "inventory"),
                        help=help_text("Plantilla del proyecto inicial"))
    source.add_argument("--script", help=help_text("Script de Python existente relativo al proyecto"))
    source.add_argument("--module", help=help_text("Módulo de Python local, como paquete.modulo"))
    source.add_argument("--csv", help=help_text("CSV existente relativo al proyecto para crear un informe"))
    source.add_argument("--csv-directory", help=help_text("Directorio de CSV relativo al proyecto para crear un informe"))
    source.add_argument("--csv-glob", action="append", help=help_text("Patrón CSV relativo para crear un informe; se puede repetir"))
    sub.add_argument("--group-by", help=help_text("Columna del CSV para agrupar filas"))
    sub.add_argument("--sum-column", help=help_text("Columna numérica del CSV para sumar"))
    sub.add_argument("--delimiter", choices=(*DELIMITERS, "auto"), help="CSV field separator, default comma")
    sub.add_argument("--no-python-imports", action="store_true", help=help_text("Desactivar el seguimiento de importaciones locales"))
    sub.add_argument("--input", action="append", default=[], help=help_text("Archivo de entrada relativo; se puede repetir"))
    sub.add_argument("--input-glob", action="append", default=[], help=help_text("Patrón de entrada relativo; se puede repetir"))
    sub.add_argument("--require-input-globs", action="store_true", help=help_text("Requerir archivos para cada patrón de entrada"))
    sub.add_argument("--exclude-glob", action="append", default=[], help=help_text("Patrón de exclusión relativo; se puede repetir"))
    sub.add_argument("--pass-env", action="append", default=[], help=help_text("Variable de entorno requerida; se puede repetir"))
    sub.add_argument("--output", action="append", default=[], help=help_text("Archivo de salida relativo; se puede repetir"))
    sub.add_argument("--arg", action="append", default=[], help=help_text("Argumento para el script; se puede repetir"))
    csv_command = commands.add_parser("csv", help="Inspect and preview CSV reports")
    csv_commands = csv_command.add_subparsers(dest="csv_command", required=True)
    inspect = csv_commands.add_parser("inspect", help="Inspect column names and observed types without showing row values")
    inspect.add_argument("path", help="UTF-8 CSV file")
    inspect.add_argument("--rows", type=int, default=100, help="Maximum data rows to sample, from 1 to 10000")
    inspect.add_argument("--delimiter", choices=(*DELIMITERS, "auto"), default="comma", help="CSV field separator")
    inspect.add_argument("--json", action="store_true", help="Print the inspection as JSON")
    preview_csv = csv_commands.add_parser("preview", help="Preview a report without creating project files")
    preview_csv.add_argument("path", help="UTF-8 CSV file")
    preview_csv.add_argument("--group-by", required=True, help="Column to group rows by")
    preview_csv.add_argument("--sum-column", help="Numeric column to sum")
    preview_csv.add_argument("--delimiter", choices=(*DELIMITERS, "auto"), default="comma", help="CSV field separator")
    preview_csv.add_argument("--json", action="store_true", help="Print the summary as JSON")
    task = commands.add_parser("task", help=help_text("Modificar tareas de un flujo"))
    task_commands = task.add_subparsers(dest="task_command", required=True)
    add = task_commands.add_parser("add", help=help_text("Añadir una tarea de script a un flujo"))
    add.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    add.add_argument("name", help=help_text("Nombre de la nueva tarea"))
    add_source = add.add_mutually_exclusive_group(required=True)
    add_source.add_argument("--script", help=help_text("Script de Python existente relativo al proyecto"))
    add_source.add_argument("--module", help=help_text("Módulo de Python local, como paquete.modulo"))
    add.add_argument("--no-python-imports", action="store_true", help=help_text("Desactivar el seguimiento de importaciones locales"))
    add.add_argument("--input", action="append", default=[], help=help_text("Archivo de entrada relativo; se puede repetir"))
    add.add_argument("--input-glob", action="append", default=[], help=help_text("Patrón de entrada relativo; se puede repetir"))
    add.add_argument("--require-input-globs", action="store_true", help=help_text("Requerir archivos para cada patrón de entrada"))
    add.add_argument("--exclude-glob", action="append", default=[], help=help_text("Patrón de exclusión relativo; se puede repetir"))
    add.add_argument("--pass-env", action="append", default=[], help=help_text("Variable de entorno requerida; se puede repetir"))
    add.add_argument("--output", action="append", default=[], help=help_text("Archivo de salida relativo; se puede repetir"))
    add.add_argument("--arg", action="append", default=[], help=help_text("Argumento para el script; se puede repetir"))
    add.add_argument("--depends-on", action="append", default=[], help=help_text("Tarea previa; se puede repetir"))
    add.add_argument("--dry-run", action="store_true", help=help_text("Previsualizar sin modificar el flujo"))
    add.add_argument("--json", action="store_true")
    add.add_argument("--language", choices=("es", "en"), default="en")
    update = task_commands.add_parser("update", help=help_text("Actualizar los campos de una tarea"))
    update.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    update.add_argument("name", help=help_text("Nombre de la tarea a actualizar"))
    update.add_argument("--set", dest="set_fields", action="append", default=[], metavar="FIELD=JSON",
                        help=help_text("Asignar un campo mediante FIELD=JSON. Se puede repetir"))
    update.add_argument("--unset", dest="unset_fields", action="append", default=[], metavar="FIELD",
                        help=help_text("Quitar un campo opcional. Se puede repetir"))
    for singular in ("input", "output", "dependency"):
        update.add_argument(f"--add-{singular}", action="append", default=[], metavar="VALUE",
                            help=help_text("Añadir un valor a la lista. Se puede repetir"))
        update.add_argument(f"--remove-{singular}", action="append", default=[], metavar="VALUE",
                            help=help_text("Quitar un valor de la lista. Se puede repetir"))
    update.add_argument("--dry-run", action="store_true", help=help_text("Previsualizar sin modificar el flujo"))
    update.add_argument("--json", action="store_true")
    update.add_argument("--language", choices=("es", "en"), default="en")
    remove = task_commands.add_parser("remove", help=help_text("Quitar tareas de un flujo"))
    remove.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    remove.add_argument("name", help=help_text("Nombre de la tarea a quitar"))
    remove.add_argument("--cascade", action="store_true", help=help_text("Quitar también las tareas dependientes"))
    remove.add_argument("--dry-run", action="store_true", help=help_text("Previsualizar sin modificar el flujo"))
    remove.add_argument("--json", action="store_true")
    remove.add_argument("--language", choices=("es", "en"), default="en")
    rename = task_commands.add_parser("rename", help=help_text("Renombrar una tarea y sus referencias"))
    rename.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    rename.add_argument("name", help=help_text("Nombre actual de la tarea"))
    rename.add_argument("new_name", help=help_text("Nuevo nombre de la tarea"))
    rename.add_argument("--dry-run", action="store_true", help=help_text("Previsualizar sin modificar el flujo"))
    rename.add_argument("--json", action="store_true")
    rename.add_argument("--language", choices=("es", "en"), default="en")
    ci = commands.add_parser("ci", help=help_text("Configurar integraciones de CI"))
    ci_commands = ci.add_subparsers(dest="ci_command", required=True)
    ci_init = ci_commands.add_parser("init", help=help_text("Crear una integración de GitHub Actions"))
    ci_init.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    ci_init.add_argument("--target", action="append", default=[], help=help_text("Tarea objetivo; se puede repetir"))
    ci_init.add_argument("--jobs", type=int, default=1, help=help_text("Número máximo de tareas simultáneas"))
    ci_init.add_argument("--requirements", help=help_text("Archivo de dependencias de Python relativo al repositorio"))
    ci_init.add_argument("--python-version", default="3.11", help=help_text("Versión de Python para ejecutar la acción"))
    ci_init.add_argument("--evidence", action="store_true", help=help_text("Subir el paquete de ejecución y el informe JUnit como artefactos"))
    ci_init.add_argument("--action-ref", help=help_text("Repositorio de la acción y SHA completo"))
    ci_init.add_argument("--json", action="store_true")
    ci_init.add_argument("--language", choices=("es", "en"), default="en")
    sub = commands.add_parser("bundle", help=help_text("Exportar y verificar paquetes de ejecución"))
    bundles = sub.add_subparsers(dest="bundle_command", required=True)
    export = bundles.add_parser("export", help=help_text("Crear un paquete sin sobrescribir archivos"))
    export.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    export.add_argument("destination", help=help_text("Archivo ZIP nuevo"))
    export.add_argument("--root", default=".")
    export.add_argument("--include-logs", action="store_true", help=help_text("Incluir salida de consola, que puede contener secretos"))
    export.add_argument("--include-artifacts", action="store_true", help=help_text("Incluir archivos de salida, que pueden contener datos sensibles"))
    export.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del informe Markdown"))
    export.add_argument("--json", action="store_true")
    verify = bundles.add_parser("verify", help=help_text("Verificar un paquete sin extraerlo"))
    verify.add_argument("source", help=help_text("Archivo ZIP"))
    verify.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    verify.add_argument("--json", action="store_true")
    inspect = bundles.add_parser("inspect", help=help_text("Consultar el resumen de un paquete verificado"))
    inspect.add_argument("source", help=help_text("Archivo ZIP"))
    inspect.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    inspect.add_argument("--json", action="store_true")
    diagnosis = bundles.add_parser("diagnose", help=help_text("Diagnosticar fallos y bloqueos registrados"))
    diagnosis.add_argument("source", help=help_text("Archivo ZIP"))
    diagnosis.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    formats = diagnosis.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true", help=help_text("Exportar el diagnóstico en Markdown"))
    diagnosis.add_argument("--language", choices=("en", "es"), default="en")
    report = bundles.add_parser("report", help=help_text("Leer el informe de un paquete verificado"))
    report.add_argument("source", help=help_text("Archivo ZIP"))
    report.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    report.add_argument("--html", action="store_true", help=help_text("Exportar un informe HTML autónomo"))
    report.add_argument("--language", choices=("es", "en"), help=help_text("Idioma del informe"))
    report.add_argument("--json", action="store_true")
    trace = bundles.add_parser("trace", help=help_text("Exportar una traza de un paquete verificado"))
    trace.add_argument("source", help=help_text("Archivo ZIP"))
    trace.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    graph = bundles.add_parser("graph", help=help_text("Exportar el grafo Mermaid de un paquete verificado"))
    graph.add_argument("source", help=help_text("Archivo ZIP"))
    graph.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    graph.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del informe"))
    graph.add_argument("--json", action="store_true")
    timing = bundles.add_parser("timing", help=help_text("Consultar tiempos de un paquete verificado"))
    timing.add_argument("source", help=help_text("Archivo ZIP"))
    timing.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    timing.add_argument("--baseline", help=help_text("Paquete de referencia para comparar tiempos"))
    timing.add_argument("--baseline-sha256", help=help_text("Comprobar la huella SHA-256 del paquete de referencia"))
    timing.add_argument("--max-regression", type=float,
                        help=help_text("Limitar el aumento del tiempo total en segundos respecto a la referencia"))
    timing.add_argument("--max-task-regression", type=float, metavar="SECONDS",
                        help=help_text("Limitar el aumento de cada tarea respecto a la referencia"))
    timing.add_argument("--json", action="store_true")
    unpack = bundles.add_parser("unpack", help=help_text("Extraer artefactos verificados en un directorio nuevo"))
    unpack.add_argument("source", help=help_text("Archivo ZIP"))
    unpack.add_argument("destination", help=help_text("Directorio de destino nuevo"))
    unpack.add_argument("--sha256", help=help_text("Comprobar la huella SHA-256 esperada del paquete"))
    unpack.add_argument("--preserve-modes", action="store_true", help=help_text("Conservar permisos de salida registrados"))
    unpack.add_argument("--json", action="store_true")
    compare = bundles.add_parser("diff", help=help_text("Comparar dos paquetes verificados"))
    compare.add_argument("before", help=help_text("Paquete anterior"))
    compare.add_argument("after", help=help_text("Paquete posterior"))
    compare.add_argument("--before-sha256", help=help_text("Comprobar la huella SHA-256 del paquete anterior"))
    compare.add_argument("--after-sha256", help=help_text("Comprobar la huella SHA-256 del paquete posterior"))
    formats = compare.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true")
    compare.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma de Markdown"))
    compare.add_argument("--changed-only", action="store_true", help=help_text("Ocultar tareas sin cambios confirmados"))
    for command in ("plan", "run"):
        sub = commands.add_parser(command, help=help_text("Mostrar el orden de las tareas" if command == "plan"
                                                         else "Ejecutar un flujo local"))
        sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
        sub.add_argument("targets", nargs="*", help=help_text("Tareas finales, opcionales"))
        output = sub.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true", help=help_text("Mostrar JSON"))
        if command == "plan":
            output.add_argument("--dot", action="store_true", help=help_text("Exportar el grafo en formato Graphviz DOT"))
            output.add_argument("--mermaid", action="store_true", help=help_text("Exportar el grafo en formato Mermaid"))
            sub.add_argument("--schedule", action="store_true", help=help_text("Agrupar tareas en rondas paralelas compatibles"))
            sub.add_argument("--estimate-from", help=help_text("Estimar tiempos desde una ejecución anterior"))
            sub.add_argument("--scale-to", type=int, help=help_text("Comparar de 1 a N trabajadores"))
            sub.add_argument("--jobs", type=int, help=help_text("Máximo de tareas por ronda"))
        if command == "run":
            output.add_argument("--events", action="store_true", help=help_text("Emitir eventos JSON por línea en tiempo real"))
            sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del resumen de ejecución"))
            cache_mode = sub.add_mutually_exclusive_group()
            cache_mode.add_argument("--no-cache", action="store_true", help=help_text("Ejecutar también las tareas en caché"))
            cache_mode.add_argument("--restore", action="store_true", help=help_text("Restaurar salidas desde el almacén local"))
            sub.add_argument("--resume", help=help_text("Reutilizar resultados verificados de una ejecución fallida"))
            sub.add_argument("--force", action="append", metavar="TASK", help=help_text("Repetir una tarea aunque tenga caché; se puede repetir"))
            sub.add_argument("--jobs", type=int, default=1, help=help_text("Máximo de tareas simultáneas"))
            sub.add_argument("--run-timeout", type=float, metavar="SECONDS",
                             help=help_text("Limitar la duración de toda la ejecución en segundos"))
            sub.add_argument("--keep-going", action="store_true", help=help_text("Continuar las tareas independientes tras un fallo"))
            sub.add_argument("--explain", action="store_true", help=help_text("Explicar las decisiones de caché"))
            _selection_arguments(sub)
    sub = commands.add_parser("watch", help=help_text("Repetir tareas cuando cambian sus entradas"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("targets", nargs="*", help=help_text("Tareas finales, opcionales"))
    sub.add_argument("--interval", type=float, default=0.5, help=help_text("Intervalo de consulta en segundos"))
    sub.add_argument("--debounce", type=float, default=0.5, help=help_text("Espera tras el último cambio en segundos"))
    sub.add_argument("--jobs", type=int, default=1, help=help_text("Máximo de tareas simultáneas"))
    cache_mode = sub.add_mutually_exclusive_group()
    cache_mode.add_argument("--no-cache", action="store_true", help=help_text("Ejecutar también las tareas en caché"))
    cache_mode.add_argument("--restore", action="store_true", help=help_text("Restaurar salidas desde el almacén local"))
    sub.add_argument("--keep-going", action="store_true", help=help_text("Continuar las tareas independientes tras un fallo"))
    sub.add_argument("--run-timeout", type=float, metavar="SECONDS",
                     help=help_text("Limitar la duración de toda la ejecución en segundos"))
    sub.add_argument("--json", action="store_true", help=help_text("Emitir eventos de seguimiento JSON por línea"))
    sub = commands.add_parser("doctor", help=help_text("Comprobar ejecutables y archivos sin ejecutar tareas"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("targets", nargs="*", help=help_text("Tareas finales, opcionales"))
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--hints", action="store_true", help=help_text("Mostrar sugerencias para resolver incidencias"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma de los diagnósticos"))
    sub = commands.add_parser("preview", help=help_text("Prever la reutilización sin ejecutar tareas"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("targets", nargs="*", help=help_text("Tareas finales, opcionales"))
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--restore", action="store_true", help=help_text("Prever la restauración de artefactos"))
    sub.add_argument("--no-cache", action="store_true", help=help_text("Prever una ejecución sin reutilizar caché"))
    sub.add_argument("--resume", help=help_text("Prever la reanudación de una ejecución fallida"))
    sub.add_argument("--force", action="append", metavar="TASK", help=help_text("Repetir una tarea aunque tenga caché; se puede repetir"))
    _selection_arguments(sub)
    sub = commands.add_parser("explain", help=help_text("Explicar cambios frente a una ejecución guardada"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("targets", nargs="*", help=help_text("Tareas finales, opcionales"))
    sub.add_argument("--against", required=True, help=help_text("Ejecución de referencia"))
    sub.add_argument("--restore", action="store_true", help=help_text("Prever la restauración de artefactos"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("impact", help=help_text("Consultar tareas afectadas por cambios de archivos"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("paths", nargs="*", help=help_text("Rutas relativas al proyecto que cambiaron"))
    sub.add_argument("--git", action="store_true", help=help_text("Incluir cambios detectados por Git"))
    sub.add_argument("--base", help=help_text("Comparar el árbol actual con una referencia Git"))
    sub.add_argument("--target", action="append", help=help_text("Limitar a una tarea final; se puede repetir"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("schema", help=help_text("Mostrar un esquema JSON"))
    schema_kind = sub.add_mutually_exclusive_group()
    schema_kind.add_argument("--events", action="store_true", help=help_text("Mostrar el esquema de eventos"))
    schema_kind.add_argument("--watch", action="store_true", help=help_text("Mostrar el esquema de eventos de seguimiento"))
    sub = commands.add_parser("dashboard", help=help_text("Abrir el panel local"))
    sub.add_argument("--root", help=help_text("Proyecto existente para consultar en modo de solo lectura"))
    sub.add_argument("--workflow", help=help_text("Flujo del proyecto para consultar el impacto de cambios"))
    sub.add_argument("--allow-run", action="store_true", help=help_text("Permitir ejecutar el flujo configurado desde el panel"))
    sub.add_argument("--port", type=int, default=0, help=help_text("Puerto local, 0 elige uno libre"))
    sub.add_argument("--no-browser", action="store_true", help=help_text("Mostrar la dirección sin abrir el navegador"))
    sub.add_argument("--allowed-origin", help=help_text("Origen HTTPS exacto de un proxy de confianza"))
    sub = commands.add_parser("validate", help=help_text("Validar un flujo sin ejecutarlo"))
    sub.add_argument("workflow", help=help_text("Archivo JSON del flujo"))
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma de los diagnósticos"))
    sub = commands.add_parser("workflow-diff", help=help_text("Comparar dos definiciones de flujo"))
    sub.add_argument("before", nargs="?", help=help_text("Archivo del flujo anterior"))
    sub.add_argument("after", help=help_text("Archivo del flujo posterior"))
    sub.add_argument("--base", help=help_text("Comparar el flujo actual con una referencia Git"))
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true", help=help_text("Exportar la comparación en Markdown"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del informe Markdown"))
    sub.add_argument("--check", action="store_true", help=help_text("Indicar cambios de definición mediante el código de salida"))
    sub = commands.add_parser("prune", help=help_text("Prever o eliminar artefactos sin referencias"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--apply", action="store_true", help=help_text("Eliminar los artefactos sin referencias"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("prune-runs", help=help_text("Prever o eliminar ejecuciones antiguas"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--keep", type=int, required=True, help=help_text("Número mínimo de ejecuciones recientes a conservar"))
    sub.add_argument("--older-than-days", type=int, metavar="DAYS",
                     help=help_text("Eliminar solo ejecuciones anteriores a este número de días"))
    sub.add_argument("--apply", action="store_true", help=help_text("Eliminar las ejecuciones seleccionadas"))
    sub.add_argument("--json", action="store_true")
    for command, description in (("pin", "Fijar una ejecución para conservarla"),
                                 ("unpin", "Quitar la marca de una ejecución"),
                                 ("pins", "Listar ejecuciones fijadas")):
        sub = commands.add_parser(command, help=help_text(description))
        if command != "pins":
            sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
        if command == "pin":
            sub.add_argument("--note", default="", help=help_text("Nota para la ejecución fijada"))
        sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
        sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("prune-cache", help=help_text("Prever o eliminar entradas antiguas de caché"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--keep", type=int, required=True, help=help_text("Número de entradas recientes de caché a conservar"))
    sub.add_argument("--apply", action="store_true", help=help_text("Eliminar las entradas de caché seleccionadas"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("audit", help=help_text("Comprobar la integridad del historial y los artefactos"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("recover-prune", help=help_text("Prever o recuperar una limpieza interrumpida"))
    sub.add_argument("--root", default=".")
    sub.add_argument("--apply", action="store_true", help=help_text("Restaurar las entradas temporales"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("unlock", help=help_text("Inspeccionar o retirar un bloqueo abandonado"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--apply", action="store_true", help=help_text("Retirar un bloqueo local abandonado confirmado"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("recover", help=help_text("Prever o recuperar una ejecución abandonada"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--apply", action="store_true", help=help_text("Finalizar la ejecución abandonada"))
    sub.add_argument("--discard-torn-tail", action="store_true",
                     help=help_text("Permitir recuperar una última línea incompleta y conservar el historial original"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("history", help=help_text("Listar ejecuciones guardadas"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--status", action="append", choices=("running", "succeeded", "failed", "interrupted"),
                     help=help_text("Filtrar por estado de ejecución; se puede repetir"))
    sub.add_argument("--task", action="append", help=help_text("Filtrar por tarea registrada; se puede repetir"))
    sub.add_argument("--limit", type=int, help=help_text("Número máximo de resultados"))
    sub.add_argument("--offset", type=int, default=0, help=help_text("Número de resultados filtrados que se omiten"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("stats", help=help_text("Resumir tiempos de ejecuciones comparables"))
    sub.add_argument("--root", default=".")
    sub.add_argument("--limit", type=int, default=50, help=help_text("Máximo de ejecuciones recientes a examinar"))
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true", help=help_text("Exportar las estadísticas en Markdown"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del informe Markdown"))
    sub = commands.add_parser("diagnose", help=help_text("Diagnosticar fallos y bloqueos registrados"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".")
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true", help=help_text("Exportar el diagnóstico en Markdown"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del diagnóstico de texto o Markdown"))
    sub = commands.add_parser("show", help=help_text("Consultar una ejecución guardada"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub = commands.add_parser("cancel", help=help_text("Solicitar la cancelación de una ejecución activa"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("events", help=help_text("Leer los eventos guardados de una ejecución"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub = commands.add_parser("logs", help=help_text("Leer los registros de salida de una tarea"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("task", help=help_text("Nombre de la tarea"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--stream", choices=("both", "stdout", "stderr"), default="both",
                     help=help_text("Salida que quieres consultar"))
    log_mode = sub.add_mutually_exclusive_group()
    log_mode.add_argument("--follow", action="store_true", help=help_text("Seguir una salida en curso; requiere --stream stdout o stderr"))
    log_mode.add_argument("--attempt", type=int, help=help_text("Leer la salida guardada de un intento concreto"))
    sub = commands.add_parser("report", help=help_text("Exportar un informe de una ejecución"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma del informe"))
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--html", action="store_true", help=help_text("Exportar un informe HTML autónomo"))
    formats.add_argument("--junit", action="store_true", help=help_text("Exportar resultados de tareas en XML JUnit"))
    formats.add_argument("--graph", action="store_true", help=help_text("Incluir un grafo Mermaid en el informe Markdown"))
    sub = commands.add_parser("timing", help=help_text("Analizar duraciones y ruta crítica de una ejecución"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    baseline = sub.add_mutually_exclusive_group()
    baseline.add_argument("--baseline", help=help_text("Comparar las duraciones con una ejecución anterior"))
    baseline.add_argument("--baseline-pinned", action="store_true", help=help_text("Usar la referencia fijada comparable más reciente"))
    baseline.add_argument("--baseline-history", type=int, metavar="N", help=help_text("Usar la mediana de hasta N ejecuciones comparables"))
    sub.add_argument("--min-samples", type=int, metavar="N", help=help_text("Mínimo de muestras para la referencia histórica"))
    sub.add_argument("--max-regression", type=float, metavar="SECONDS",
                     help=help_text("Limitar el aumento del tiempo total en segundos respecto a la referencia"))
    sub.add_argument("--max-task-regression", type=float, metavar="SECONDS",
                     help=help_text("Limitar el aumento de cada tarea respecto a la referencia"))
    sub.add_argument("--json", action="store_true")
    sub = commands.add_parser("timeline", help=help_text("Consultar el solapamiento de tareas en una ejecución"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--trace", action="store_true", help=help_text("Exportar una traza compatible con Chrome"))
    sub = commands.add_parser("diff", help=help_text("Comparar dos ejecuciones"))
    sub.add_argument("before", help=help_text("Identificador de la primera ejecución"))
    sub.add_argument("after", help=help_text("Identificador de la segunda ejecución"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    formats = sub.add_mutually_exclusive_group()
    formats.add_argument("--json", action="store_true")
    formats.add_argument("--markdown", action="store_true", help=help_text("Exportar la comparación en Markdown"))
    sub.add_argument("--language", choices=("en", "es"), default="en", help=help_text("Idioma de Markdown"))
    sub.add_argument("--changed-only", action="store_true", help=help_text("Ocultar tareas sin cambios confirmados"))
    sub = commands.add_parser("verify", help=help_text("Comprobar archivos frente a una ejecución"))
    sub.add_argument("id", help=help_text("Identificador completo o prefijo único"))
    sub.add_argument("--root", default=".", help=help_text("Directorio del proyecto"))
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--inputs", action="store_true", help=help_text("Comprobar también las entradas registradas"))
    sub.add_argument("--workflow", metavar="PATH", help=help_text("Comprobar también el flujo y el entorno actuales"))
    return parser


def _selection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--affected", action="append", metavar="PATH", help=help_text("Seleccionar tareas afectadas por esta ruta; se puede repetir"))
    parser.add_argument("--git", action="store_true", help=help_text("Seleccionar tareas según cambios locales de Git"))
    parser.add_argument("--base", help=help_text("Seleccionar tareas según cambios respecto a una referencia Git"))


def _json(value: object) -> None:
    write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _event(value: dict) -> None:
    try:
        write_bytes((json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        sys.stdout.flush()
    except OSError as exc:
        # The Windows CRT can report a closed pipe as EINVAL.
        if os.name == "nt" and (exc.errno == errno.EINVAL or getattr(exc, "winerror", None) in (109, 232)):
            raise BrokenPipeError(errno.EPIPE, "Event pipe closed") from exc
        raise


def write_bytes(content: bytes) -> None:
    binary_output = getattr(sys.stdout, "buffer", None)
    if binary_output is not None:
        binary_output.write(content)
    else:
        sys.stdout.write(content.decode("utf-8", errors="replace"))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "bundle":
            if args.bundle_command == "diagnose":
                try:
                    result = diagnose_bundle(args.source, expected_sha256=args.sha256)
                except WorkflowError as exc:
                    if args.json:
                        _json({"status": "invalid", "error": str(exc)})
                    else:
                        print(f"Paquete no válido: {exc}", file=sys.stderr)
                    return 1
                if args.json:
                    _json(result)
                else:
                    write_bytes(render_diagnosis(result, language=args.language).encode("utf-8"))
                return 0
            if args.bundle_command == "timing":
                if not args.baseline and (args.baseline_sha256 is not None or args.max_regression is not None
                                          or args.max_task_regression is not None):
                    raise WorkflowError("La huella y el límite de regresión requieren un paquete de referencia")
                for limit in (args.max_regression, args.max_task_regression):
                    if limit is not None and (not math.isfinite(limit) or limit < 0):
                        raise WorkflowError("El límite de regresión debe ser un número finito no negativo")
                try:
                    if args.baseline:
                        result = compare_bundle_timing(args.source, args.baseline, sha256=args.sha256,
                                                       baseline_sha256=args.baseline_sha256,
                                                       max_regression_seconds=args.max_regression,
                                                       max_task_regression_seconds=args.max_task_regression)
                    else:
                        result = bundle_timing(args.source, expected_sha256=args.sha256)
                except WorkflowError as exc:
                    if args.json:
                        _json({"status": "invalid", "error": str(exc)})
                    else:
                        print(f"Tiempos no disponibles: {exc}", file=sys.stderr)
                    return 1
                if args.json:
                    _json(result)
                else:
                    timing = result["timing"]
                    print(f"{result['workflow_file']} · {timing['run_id']} · {timing['wall_seconds']} s")
                    for task in timing["tasks"]:
                        print(f"  {task['name']}: {task['seconds']} s")
                    if "comparison" in result:
                        print(f"Referencia: {result['comparison']['baseline_id']}")
                        print(f"Cambio de tiempo total: {result['comparison']['wall_delta_seconds']} s")
                        print(f"Comparabilidad: {result['timing_comparability']['reason'] or 'comparable'}")
                    if "budget" in result:
                        print(f"Presupuesto: {result['budget']['status']}")
                    if "task_budget" in result:
                        print(f"Presupuesto por tarea: {result['task_budget']['status']}")
                        for task in result["task_budget"]["tasks"]:
                            if task["regressed"]:
                                print(f"  {task['name']}: {task['delta_seconds']:+g} s")
                return budget_exit_code(*(result[key] for key in ("budget", "task_budget") if key in result))
            if args.bundle_command == "trace":
                try:
                    _json(bundle_trace(args.source, expected_sha256=args.sha256))
                except WorkflowError as exc:
                    print(f"Traza no disponible: {exc}", file=sys.stderr)
                    return 1
                return 0
            if args.bundle_command == "graph":
                try:
                    result = bundle_graph(args.source, expected_sha256=args.sha256, language=args.language)
                except WorkflowError as exc:
                    if args.json:
                        _json({"status": "unavailable", "error": str(exc)})
                    else:
                        print(f"Grafo no disponible: {exc}", file=sys.stderr)
                    return 1
                if args.json:
                    _json(result)
                else:
                    write_bytes(result["graph"].encode("utf-8"))
                return 0
            if args.bundle_command == "report":
                if args.language is not None and not args.html:
                    raise WorkflowError("El idioma solo se puede elegir al generar HTML desde un paquete")
                try:
                    result = report_bundle(args.source, expected_sha256=args.sha256, html=args.html,
                                           language=args.language or "es")
                except WorkflowError as exc:
                    if args.json:
                        _json({"status": "invalid", "error": str(exc)})
                    else:
                        print(f"Paquete no válido: {exc}", file=sys.stderr)
                    return 1
                if args.json:
                    _json(result)
                else:
                    write_bytes(result["report"].encode("utf-8"))
                return 0
            if args.bundle_command == "unpack":
                result = unpack_bundle(args.source, args.destination, expected_sha256=args.sha256,
                                       preserve_modes=args.preserve_modes)
                if args.json:
                    _json(result)
                else:
                    print(f"Artefactos extraídos en {result['destination']}")
                    for name in result["files"]:
                        print(f"  {name}")
                return 0
            if args.bundle_command == "export":
                result = export_bundle(args.id, args.destination, args.root, include_logs=args.include_logs,
                                       include_artifacts=args.include_artifacts, language=args.language)
                if args.json:
                    _json(result)
                else:
                    print(f"Paquete exportado: {result['path']}")
                    print(f"SHA-256: {result['sha256']}")
                return 0
            if args.bundle_command == "diff":
                try:
                    result = compare_bundles(args.before, args.after, before_sha256=args.before_sha256,
                                             after_sha256=args.after_sha256)
                except WorkflowError as exc:
                    if args.json:
                        _json({"status": "invalid", "error": str(exc)})
                    else:
                        print(f"Paquete no válido: {exc}", file=sys.stderr)
                    return 1
                if args.changed_only:
                    result = changed_tasks_only(result)
                if args.json:
                    _json(result)
                elif args.markdown:
                    write_bytes(render_comparison(result, language=args.language).encode("utf-8"))
                else:
                    print(f"{result['before']} -> {result['after']}")
                    for task in result["tasks"]:
                        print(f"  {task['name']}: {task['change']} ({', '.join(task['fields'])})")
                    if result.get("timing"):
                        delta = result["timing"]["wall_delta_seconds"]
                        print(f"Tiempo total: {delta:+g} s" if delta is not None else "Tiempo total: sin datos")
                    if not result["timing_comparability"]["comparable"]:
                        print(f"Tiempos no comparables: {result['timing_comparability']['reason']}")
                return 0
            try:
                result = (inspect_bundle(args.source, expected_sha256=args.sha256) if args.bundle_command == "inspect"
                          else verify_bundle(args.source, expected_sha256=args.sha256))
            except WorkflowError as exc:
                if args.json:
                    _json({"status": "invalid", "error": str(exc)})
                else:
                    print(f"Paquete no válido: {exc}", file=sys.stderr)
                return 1
            if args.json:
                _json(result)
            else:
                print(f"Paquete verificado: {result['run_id']}")
                if args.bundle_command == "inspect":
                    summary = result["summary"]
                    print(f"Estado: {summary['status']} | Inicio: {summary['started_at']}")
                    for task in summary["tasks"]:
                        print(f"  {task['name']}: {task['status']}")
            return 0
        if args.command == "ci":
            result = initialize_github_actions(args.workflow, root=Path.cwd(), targets=args.target, jobs=args.jobs,
                                               requirements=args.requirements, python_version=args.python_version, evidence=args.evidence,
                                               **({"action_ref": args.action_ref} if args.action_ref is not None else {}))
            if args.json:
                _json(result)
            else:
                print(("Created" if args.language == "en" else "Creado") + f" {result['file']}")
                if result["required_env"]:
                    label = "Configure required environment variables" if args.language == "en" else "Configura las variables de entorno requeridas"
                    print(label + ": " + ", ".join(result["required_env"]))
                print("Review the workflow before committing." if args.language == "en" else "Revisa el flujo antes de confirmarlo.")
            return 0
        if args.command == "task":
            if args.task_command == "update":
                result = update_task(args.workflow, args.name, set_fields=args.set_fields, unset_fields=args.unset_fields,
                                     lists={"inputs": (args.add_input, args.remove_input),
                                            "outputs": (args.add_output, args.remove_output),
                                            "depends_on": (args.add_dependency, args.remove_dependency)},
                                     dry_run=args.dry_run)
                if args.json:
                    _json(result)
                else:
                    if not result["changes"]:
                        print("No changes." if args.language == "en" else "Sin cambios.")
                    else:
                        label = ("Would update" if args.dry_run else "Updated") if args.language == "en" else ("Se actualizaría" if args.dry_run else "Actualizada")
                        print(f"{label} {result['task']}")
                        if args.dry_run:
                            print(json.dumps(result["changes"], indent=2, ensure_ascii=False))
                        else:
                            print(", ".join(result["changes"]))
                return 0
            if args.task_command == "rename":
                result = rename_task(args.workflow, args.name, args.new_name, dry_run=args.dry_run)
                if args.json:
                    _json(result)
                else:
                    label = ("Would rename" if args.dry_run else "Renamed") if args.language == "en" else ("Se renombraría" if args.dry_run else "Renombrada")
                    print(f"{label} {result['name']} → {result['new_name']}")
                    if result["updated_dependents"]:
                        label = ("Would update dependencies" if args.dry_run else "Updated dependencies") if args.language == "en" else ("Se actualizarían las dependencias" if args.dry_run else "Dependencias actualizadas")
                        print(label + ": " + ", ".join(result["updated_dependents"]))
                return 0
            if args.task_command == "remove":
                result = remove_task(args.workflow, args.name, cascade=args.cascade, dry_run=args.dry_run)
                if args.json:
                    _json(result)
                else:
                    label = ("Would remove" if args.dry_run else "Removed") if args.language == "en" else ("Se quitarían" if args.dry_run else "Quitadas")
                    print(label + ": " + ", ".join(result["tasks"]))
                return 0
            result = add_script_task(args.workflow, args.name, args.script, module=args.module, inputs=args.input,
                                     outputs=args.output, args=args.arg, depends_on=args.depends_on,
                                     input_globs=args.input_glob, input_excludes=args.exclude_glob, pass_env=args.pass_env,
                                     track_python_imports=not args.no_python_imports, require_input_globs=args.require_input_globs,
                                     dry_run=args.dry_run)
            if args.json:
                _json(result)
            elif args.dry_run:
                print(("Would add task" if args.language == "en" else "Se añadiría la tarea") + f": {result['task']}")
                print(json.dumps(result["definition"], indent=2, ensure_ascii=False))
            else:
                print(("Task added" if args.language == "en" else "Tarea añadida") + f": {result['task']}")
            return 0
        if args.command == "csv":
            if args.csv_command == "preview":
                try:
                    if args.group_by == args.sum_column:
                        raise ValueError("The group and sum columns must be different.")
                    path = Path(args.path)
                    delimiter = resolve_delimiters([path], args.delimiter)
                    summary = summarize_data([path], args.group_by, args.sum_column, delimiter=delimiter)
                except (OSError, UnicodeError, csv.Error, ValueError) as exc:
                    print(f"runledger: could not preview CSV: {exc}", file=sys.stderr)
                    return 2
                if args.json:
                    _json(summary)
                else:
                    print(render_csv_report(summary), end="")
                return 0
            try:
                result = inspect_csv(args.path, rows=args.rows, delimiter=args.delimiter)
            except (OSError, UnicodeError, csv.Error, ValueError) as exc:
                print(f"runledger: could not inspect CSV: {exc}", file=sys.stderr)
                return 2
            if args.json:
                _json(result)
            else:
                suffix = " (sample limited)" if result["truncated"] else ""
                if args.delimiter == "auto":
                    print(f"Detected separator: {result['delimiter']}")
                print(f"Sampled {result['sampled_rows']} rows{suffix}")
                for column in result["columns"]:
                    name = json.dumps(column["name"], ensure_ascii=False)
                    print(f"  {name}: {column['observed_type']} "
                          f"({column['numeric']} numeric, {column['text']} text, {column['empty']} empty)")
                if result["possible_delimiters"]:
                    print("  The header may use another separator. Try --delimiter "
                          + " or --delimiter ".join(result["possible_delimiters"]))
            return 0
        if args.command == "init":
            if args.delimiter is not None and not (args.csv or args.csv_directory is not None or args.csv_glob):
                raise WorkflowError("El delimitador requiere una fuente CSV", code="missing_csv",
                                    english="--delimiter requires --csv, --csv-directory or --csv-glob.")
            if args.csv is None and args.csv_directory is None and not args.csv_glob and (args.group_by is not None or args.sum_column is not None):
                raise WorkflowError("Las columnas requieren una fuente CSV", code="missing_csv",
                                    english="Column options require --csv, --csv-directory or --csv-glob.")
            if args.script is None and args.module is None and (args.input or args.output or args.arg or args.input_glob or (args.exclude_glob and not args.csv_glob) or args.pass_env or args.no_python_imports or args.require_input_globs):
                raise WorkflowError("Las opciones requieren --script o --module", code="missing_script",
                                    english="Script options require --script or --module.")
            if args.csv_glob:
                result = initialize_csv_globs(args.directory, args.csv_glob, args.exclude_glob,
                                              group_by=args.group_by, sum_column=args.sum_column,
                                              delimiter=args.delimiter or "comma", dry_run=args.dry_run)
            elif args.csv_directory is not None:
                result = initialize_csv_directory(args.directory, args.csv_directory, group_by=args.group_by,
                                                  sum_column=args.sum_column, delimiter=args.delimiter or "comma",
                                                  dry_run=args.dry_run)
            elif args.csv is not None:
                result = initialize_csv_project(args.directory, args.csv, group_by=args.group_by,
                                                sum_column=args.sum_column, delimiter=args.delimiter or "comma",
                                                dry_run=args.dry_run)
            elif args.script is not None or args.module is not None:
                result = initialize_script_project(args.directory, args.script, module=args.module, inputs=args.input,
                                                   outputs=args.output, args=args.arg, input_globs=args.input_glob,
                                                   input_excludes=args.exclude_glob, pass_env=args.pass_env,
                                                   track_python_imports=not args.no_python_imports,
                                                   require_input_globs=args.require_input_globs, dry_run=args.dry_run)
            else:
                result = initialize_project(args.directory, template=args.template or "sales", dry_run=args.dry_run)
            if args.json:
                _json(result)
            elif args.dry_run:
                print(("Project preview in " if args.language == "en" else "Vista previa en ") + result["directory"])
                for name in result["files"]:
                    print(f"  {name}")
                for name in result["preserved"]:
                    print(f"  {name} " + ("(preserved)" if args.language == "en" else "(conservado)"))
                print("\nworkflow.json preview" if args.language == "en" else "\nVista previa de workflow.json")
                _json(result["workflow"])
                print("No files written." if args.language == "en" else "No se escribieron archivos.")
            elif args.language == "en":
                print(f"Project created in {result['directory']}")
                for name in result["files"]:
                    print(f"  {name}")
                for name in result["preserved"]:
                    print(f"  {name} (preserved)")
                target = " report" if args.script is None and args.module is None and (args.template or "sales") != "failure-recovery" else ""
                print(f"From the project directory, run: runledger run workflow.json{target} --language en")
            else:
                print(f"Proyecto creado en {result['directory']}")
                for name in result["files"]:
                    print(f"  {name}")
                for name in result["preserved"]:
                    print(f"  {name} (conservado)")
                target = " report" if args.script is None and args.module is None and (args.template or "sales") != "failure-recovery" else ""
                print(f"Con Runledger instalado, ejecuta desde el proyecto: runledger run workflow.json{target}")
            return 0
        if args.command == "dashboard":
            from .dashboard import serve_dashboard
            if not 0 <= args.port <= 65535:
                raise WorkflowError("El puerto debe estar entre 0 y 65535")
            serve_dashboard(args.port, browser=not args.no_browser,
                            root=Path(args.root) if args.root is not None else None,
                            workflow_path=Path(args.workflow) if args.workflow is not None else None,
                            allow_run=args.allow_run, allowed_origin=args.allowed_origin)
            return 0
        if args.command == "schema":
            name = "watch.schema.json" if args.watch else "events.schema.json" if args.events else "workflow.schema.json"
            write_bytes(files("runledger").joinpath(name).read_bytes())
            return 0
        if args.command == "cancel":
            result = cancel_run(args.id, args.root)
            if args.json:
                _json(result)
            else:
                print(f"Cancelación solicitada: {result['id']}")
            return 0
        if args.command == "events":
            for event in run_journal(args.id, args.root):
                _event(event)
            return 0
        if args.command == "doctor":
            result = inspect_prerequisites(load_workflow(args.workflow), args.targets, hints=args.hints, language=args.language)
            if args.json:
                _json(result)
            else:
                if args.language == "en":
                    lines = ["Environment ready" if result["status"] == "ready" else "Prerequisite issues found"]
                else:
                    lines = ["Entorno preparado" if result["status"] == "ready" else "Se detectaron incidencias"]
                for issue in result["issues"]:
                    detail = issue.get("path", issue.get("variable"))
                    lines.append(f"  {issue['task']}: {issue['code']}" + (f" · {detail}" if detail else ""))
                    if args.hints:
                        lines.append(f"    {issue['hint']}")
                if result["warnings"]:
                    lines.append("Warnings" if args.language == "en" else "Advertencias")
                    for warning in result["warnings"]:
                        lines.append(f"  {warning['task']}: {warning['code']} · {warning['path']}")
                        if args.hints:
                            lines.append(f"    {warning['hint']}")
                write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
            return 0 if result["status"] == "ready" else 1
        if args.command == "preview":
            if args.no_cache and (args.restore or args.resume):
                raise WorkflowError("No se puede restaurar ni reanudar con la caché desactivada")
            workflow = load_workflow(args.workflow)
            selection = select_affected(workflow, args.targets, args.affected, git=args.git, base=args.base)
            targets = [task["name"] for task in selection["impact"]["tasks"]] if selection is not None else args.targets
            if selection is not None and not targets:
                validate_forced_tasks([], args.force, use_cache=not args.no_cache)
                if args.resume:
                    load_candidates(args.resume, workflow)
                result = []
            else:
                result = preview_workflow(workflow, targets, restore=args.restore, resume=args.resume,
                                          use_cache=not args.no_cache, force=args.force)
            if args.json:
                _json(result)
            else:
                if selection is not None and not result:
                    print("Ninguna tarea afectada")
                for task in result:
                    detail = f" · {task['path']}" if task['reason'] in ("working_directory_missing", "working_directory_not_directory") else ""
                    print(f"{task['name']}: {task['status']} ({task['reason']}){detail}")
                    for issue in task.get("issues", []):
                        print(f"  {issue['code']} · {issue['path']}")
                    if task.get("patterns"):
                        print("  Patrones sin archivos: " + ", ".join(task["patterns"]))
            return 1 if any(task["status"] == "blocked" for task in result) else 0
        if args.command == "impact":
            if not args.paths and not args.git and args.base is None:
                raise WorkflowError("Indica rutas o usa --git o --base")
            workflow = load_workflow(args.workflow)
            git_paths = git_changed_paths(workflow.root, args.base) if args.git or args.base is not None else []
            result = analyze_impact(workflow, args.paths, args.target, git_paths=git_paths)
            if args.json:
                _json(result)
            else:
                for task in result["tasks"]:
                    reasons = [f"entrada {path}" for path in task["inputs"]]
                    reasons += [f"salida {path}" for path in task["outputs"]]
                    reasons += [f"depende de {name}" for name in task["dependencies"]]
                    if result["workflow_changed"]:
                        reasons.append("flujo modificado")
                    print(f"{task['name']}: {', '.join(reasons)}")
                if not result["tasks"]:
                    print("Ninguna tarea afectada")
                for path in result["unmatched"]:
                    print(f"Sin declaración en el flujo seleccionado: {path}")
            return 0
        if args.command == "workflow-diff":
            if (args.base is None) != (args.before is not None):
                raise WorkflowError("Indica dos archivos o un flujo y --base")
            before = workflow_from_git(args.after, args.base) if args.base is not None else load_workflow(args.before)
            result = compare_workflows(before, load_workflow(args.after))
            if args.json:
                _json(result)
            elif args.markdown:
                write_bytes(render_workflow_diff(result, language=args.language).encode("utf-8"))
            else:
                for task in result["tasks"]:
                    print(f"{task['name']}: {task['change']} ({', '.join(task['fields'])})")
                if not result["tasks"]:
                    print("Sin cambios en las tareas")
                if result["plan_changed"]:
                    print("Plan antes: " + ", ".join(result["plan_before"]))
                    print("Plan después: " + ", ".join(result["plan_after"]))
                print("Afectadas antes: " + (", ".join(result["affected_before"]) or "—"))
                print("Afectadas después: " + (", ".join(result["affected_after"]) or "—"))
            return 1 if args.check and result["changed"] else 0
        if args.command == "watch":
            def watch_event(event: dict) -> None:
                if args.json:
                    _event(event)
                elif event["event"] == "watch_run_started":
                    print("Ejecutando flujo" + (" · " + ", ".join(event["paths"]) if event["paths"] else ""), flush=True)
                elif event["event"] == "watch_run_finished":
                    print(event["run_id"] + "  " + event["status"], flush=True)
                else:
                    print("runledger: " + event["error"], file=sys.stderr, flush=True)
            watch_workflow(args.workflow, args.targets, interval=args.interval, debounce=args.debounce,
                           jobs=args.jobs, use_cache=not args.no_cache, restore=args.restore,
                           keep_going=args.keep_going, run_timeout=args.run_timeout, on_event=watch_event)
            return 0
        if args.command == "timeline":
            result = run_timeline(args.id, args.root)
            if args.trace:
                _json(timeline_trace(result))
            elif args.json:
                _json(result)
            else:
                write_bytes(render_timeline(result).encode("utf-8"))
            return 0
        if args.command == "explain":
            result = explain_workflow(load_workflow(args.workflow), args.against, args.targets, restore=args.restore)
            if args.json:
                _json(result)
            else:
                print(f"Referencia: {result['baseline']}")
                for task in result["tasks"]:
                    print(f"  {task['name']}: {task['preview']} | {task['comparison']}"
                          + (f" | {task['reason']}" if task["reason"] else ""))
                    if task["fields"]:
                        print("    Campos: " + ", ".join(task["fields"]))
                    for field, paths in task["paths"].items():
                        print(f"    {field}: " + ", ".join(paths))
            return 0
        if args.command == "validate":
            result = validate_workflow(args.workflow, language=args.language)
            if args.json:
                _json(result)
            elif result["valid"]:
                print("Valid workflow" if args.language == "en" else "Flujo válido")
            else:
                diagnostic = result["diagnostics"][0]
                print(f"{diagnostic['code']}: {diagnostic['message']}", file=sys.stderr)
                if diagnostic["location"] is not None:
                    print(f"  {diagnostic['location']}", file=sys.stderr)
            return 0 if result["valid"] else 2
        if args.command in ("plan", "run"):
            try:
                workflow = load_workflow(args.workflow)
            except WorkflowError as exc:
                if args.command == "run" and args.language == "en":
                    diagnostic = workflow_diagnostic(exc, language="en")
                    print(f"runledger: {diagnostic['code']}: {diagnostic['message']}", file=sys.stderr)
                    if diagnostic["location"] is not None:
                        print(f"  {diagnostic['location']}", file=sys.stderr)
                    return 2
                raise
            if args.command == "plan":
                if args.dot or args.mermaid:
                    if args.schedule or args.estimate_from is not None or args.jobs is not None or args.scale_to is not None:
                        raise WorkflowError("No se puede combinar un grafo con --schedule, --estimate-from, --scale-to o --jobs")
                    render = render_dot if args.dot else render_mermaid
                    write_bytes(render(workflow, args.targets).encode("utf-8"))
                    return 0
                if args.scale_to is not None:
                    if args.estimate_from is None or args.schedule or args.jobs is not None:
                        raise WorkflowError("Usa --scale-to con --estimate-from y sin --schedule ni --jobs")
                    scaling = estimate_scaling(workflow, show_run(args.estimate_from, workflow.root),
                                               args.targets, max_jobs=args.scale_to)
                    if args.json:
                        _json(scaling)
                    elif scaling["status"] == "estimated":
                        for point in scaling["points"]:
                            speedup = f"{point['speedup']}x" if point["speedup"] is not None else "—"
                            saved = f"{point['saved_seconds']} s" if point["saved_seconds"] is not None else "—"
                            print(f"{point['jobs']} trabajadores: {point['estimated_seconds']} s | {speedup} | ahorro {saved}")
                    else:
                        print(f"Estimación no disponible: {scaling['reason']}")
                    return 0 if scaling["status"] == "estimated" else 1
                if args.estimate_from is not None:
                    if args.schedule:
                        raise WorkflowError("No se puede combinar --estimate-from con --schedule")
                    estimate = estimate_schedule(workflow, show_run(args.estimate_from, workflow.root), args.targets,
                                                 jobs=1 if args.jobs is None else args.jobs)
                    if args.json:
                        _json(estimate)
                    elif estimate["status"] == "estimated":
                        print(f"Tiempo estimado: {estimate['estimated_seconds']} s")
                        print(f"Tiempo secuencial: {estimate['serial_seconds']} s")
                        print(f"Ruta crítica: {' -> '.join(estimate['critical_path'])} ({estimate['critical_path_seconds']} s)")
                        for resource, seconds in estimate["resource_seconds"].items():
                            print(f"  Recurso {resource}: {seconds} s")
                        for task in estimate["tasks"]:
                            print(f"  {task['name']}: {task['start_seconds']}–{task['finish_seconds']} s")
                    else:
                        print(f"Estimación no disponible: {estimate['reason']}")
                    return 0 if estimate["status"] == "estimated" else 1
                if args.schedule:
                    schedule = plan_schedule(workflow, args.targets, jobs=1 if args.jobs is None else args.jobs)
                    if args.json:
                        _json(schedule)
                    else:
                        for index, wave in enumerate(schedule["waves"], 1):
                            resources = ", ".join(wave["resources"]) or "—"
                            print(f"Ronda {index}: {', '.join(wave['tasks'])} | Recursos: {resources}")
                    return 0
                if args.jobs is not None:
                    raise WorkflowError("Usa --jobs junto con --schedule o --estimate-from")
                order = workflow.plan(args.targets)
                if args.json:
                    _json(order)
                else:
                    print("\n".join(order))
                return 0
            validate_run_timeout(args.run_timeout)
            targets = args.targets
            selection = select_affected(workflow, args.targets, args.affected, git=args.git, base=args.base)
            if selection is not None:
                if args.jobs < 1:
                    raise WorkflowError("jobs debe ser un entero positivo")
                if args.no_cache and (args.restore or args.resume):
                    raise WorkflowError("No se puede restaurar ni reanudar con la caché desactivada")
                impact = selection["impact"]
                targets = [task["name"] for task in impact["tasks"]]
                if not targets:
                    validate_forced_tasks([], args.force, use_cache=not args.no_cache)
                    if args.resume:
                        load_candidates(args.resume, workflow)
                    result = {"id": None, "status": "no_tasks", "tasks": [], "selection": selection}
                    if args.events:
                        _event(make_event("run_skipped", None, status="no_tasks"))
                    elif args.json:
                        _json(result)
                    elif args.language == "en":
                        write_bytes(render_run_summary(result, explain=args.explain).encode("utf-8"))
                    else:
                        print("Ninguna tarea afectada")
                        if args.explain and impact["unmatched"]:
                            print("  Sin declaración: " + ", ".join(impact["unmatched"]))
                    return 0
            result = run_workflow(workflow, targets, use_cache=not args.no_cache,
                                  restore=args.restore, jobs=args.jobs, resume=args.resume,
                                  keep_going=args.keep_going, selection=selection, force=args.force,
                                  run_timeout=args.run_timeout,
                                  on_event=_event if args.events else None)
            if args.events:
                pass
            elif args.json:
                _json(result)
            elif args.language == "en":
                write_bytes(render_run_summary(result, explain=args.explain).encode("utf-8"))
            else:
                print(f"{result['id']}  {result['status']}")
                if result.get("interruption") == "run_timeout":
                    print("  Tiempo límite de ejecución agotado")
                elif result.get("interruption") == "workflow_changed":
                    print("  El archivo del flujo cambió. Vuelve a cargarlo antes de reanudar")
                elif result.get("interruption") == "outputs_changed":
                    print("  Las salidas cambiaron antes de cerrar la ejecución")
                    for name, paths in result.get("changed_outputs", {}).items():
                        print(f"    {name}: " + ", ".join(paths))
                elif result.get("interruption") == "fingerprint_unverified":
                    print("  No se pudieron verificar las huellas finales")
                    for task in result.get("fingerprint_checks", []):
                        print(f"    {task['name']}: {task['status']}")
                        if task.get("reason") in ("dependency_changed", "dependency_unverifiable"):
                            print("      Dependencia modificada" if task["reason"] == "dependency_changed" else "      Dependencia sin verificar")
                        _print_fingerprint_details(task)
                if selection is not None and args.explain:
                    print("  Selección por cambios: " + ", ".join(selection["impact"]["paths"]))
                    if selection["impact"]["unmatched"]:
                        print("  Sin declaración: " + ", ".join(selection["impact"]["unmatched"]))
                for task in result["tasks"]:
                    print(f"  {task['name']}: {task['status']}")
                    for attempt in display_attempts(task.get("attempts")):
                        code = f" (código {attempt['returncode']})" if attempt["returncode"] is not None else ""
                        print(f"    Intento {attempt['number']}: {attempt['status']}{code}")
                    if args.explain:
                        decision = task["cache"]
                        detail = ", ".join(decision["paths"])
                        print(f"    caché: {decision['reason']}" + (f" ({detail})" if detail else ""))
                    if "error" in task:
                        print(f"    {task['error']}")
                    if "blocked_by" in task:
                        print("    Bloqueada por: " + ", ".join(task["blocked_by"]))
                    if "snapshot_changes" in task:
                        print("    Cambios: " + ", ".join(task["snapshot_changes"]))
            if result.get("interruption") == "run_timeout":
                return 124
            return 130 if result["status"] == "interrupted" else 0 if result["status"] == "succeeded" else 1
        if args.command == "prune-cache":
            result = prune_cache(args.root, keep=args.keep, apply=args.apply)
            if args.json:
                _json(result)
            else:
                print("Eliminadas" if result["applied"] else "Vista previa")
                for digest in result["removed"]:
                    print(f"  {digest}")
                print(f"{len(result['removed'])} seleccionadas, {len(result['retained'])} conservadas, {result['bytes']} bytes")
            return 0
        if args.command in ("pin", "unpin", "pins"):
            result = (list_pins(args.root) if args.command == "pins" else
                      set_pin(args.id, args.root, note=getattr(args, "note", ""), remove=args.command == "unpin"))
            if args.json:
                _json(result)
            elif args.command == "pins":
                for identifier, entry in sorted(result.items()):
                    print(f"{identifier}  {entry['pinned_at']}  {entry['note']}")
            else:
                print(result["id"], "fijada" if result["pinned"] else "sin fijar")
            return 0
        if args.command == "prune-runs":
            result = prune_runs(args.root, keep=args.keep, apply=args.apply, older_than_days=args.older_than_days)
            if args.json:
                _json(result)
            else:
                print("Eliminadas" if result["applied"] else "Vista previa")
                if "cutoff" in result:
                    print(f"Fecha límite: {result['cutoff']}")
                for identifier in result["removed"]:
                    print(f"  {identifier}")
                print(f"{len(result['removed'])} seleccionadas, {len(result['retained'])} conservadas")
            return 0
        if args.command == "prune":
            result = prune_artifacts(args.root, apply=args.apply)
            if args.json:
                _json(result)
            else:
                print("Eliminados" if result["applied"] else "Vista previa")
                for digest in result["files"]:
                    print(f"  {digest}")
                print(f"{len(result['files'])} artefactos, {result['bytes']} bytes")
            return 0
        if args.command == "recover-prune":
            result = recover_prune(args.root, apply=args.apply)
            if args.json:
                _json(result)
            else:
                print("Restauración aplicada" if result["applied"] else "Vista previa")
                for move in result["moves"]:
                    print(f"  {move['from']} -> {move['to']}")
                if "audit" in result:
                    print("Auditoría:", result["audit"])
            return 1 if result.get("audit") == "issues" else 0
        if args.command == "recover":
            result = recover_run(args.id, args.root, apply=args.apply, discard_torn_tail=args.discard_torn_tail)
            if args.json:
                _json(result)
            else:
                print(result["run_id"], result["status"])
                for name in result["tasks"]:
                    print(f"  {name}")
                if "discarded_event_bytes" in result:
                    print(f"  Línea incompleta: {result['discarded_event_bytes']} bytes · copia {result['original_journal']}")
            return 0
        if args.command == "unlock":
            result = inspect_lock(args.root, apply=args.apply)
            if args.json:
                _json(result)
            else:
                print("Bloqueo:", result["status"], "·", result.get("reason", ""),
                      f"· PID {result['pid']}" if "pid" in result else "")
                if "unlock_guard" in result:
                    guard = result["unlock_guard"]
                    print("Bloqueo de recuperación:", guard["status"], "·", guard.get("reason", ""),
                          f"· PID {guard['pid']}" if "pid" in guard else "")
            return 0
        if args.command == "audit":
            result = audit_state(args.root)
            if args.json:
                _json(result)
            else:
                print("Integridad correcta" if result["status"] == "ok" else "Se encontraron incidencias")
                for issue in result["issues"]:
                    print(f"  {issue['code']}  {issue['path']}: {issue['message']}")
                print(f"{result['counts']['runs']} ejecuciones, "
                      f"{result['counts']['cache_entries']} entradas de caché, "
                      f"{result['counts']['objects']} artefactos")
            return 0 if result["status"] == "ok" else 1
        if args.command == "report":
            if args.junit:
                report = render_junit(args.id, args.root)
            elif args.html:
                report = render_html_report(args.id, args.root, language=args.language)
            else:
                report = render_report(args.id, args.root, language=args.language, include_graph=args.graph)
            if hasattr(sys.stdout, "buffer"):
                sys.stdout.buffer.write(report.encode("utf-8"))
            else:
                print(report, end="")
            return 0
        if args.command == "timing":
            result = run_timing(args.id, args.root, baseline=args.baseline, baseline_pinned=args.baseline_pinned,
                                baseline_history=args.baseline_history, min_samples=args.min_samples,
                                max_regression_seconds=args.max_regression,
                                max_task_regression_seconds=args.max_task_regression)
            if args.json:
                _json(result)
            else:
                print(f"Ejecución {result['run_id']}")
                print(f"Tiempo total: {result['wall_seconds']} s")
                print(f"Suma de tareas medidas: {result['task_seconds']} s")
                if result["complete"]:
                    print(f"Ruta crítica: {' -> '.join(result['critical_path'])} ({result['critical_path_seconds']} s)")
                else:
                    print("Ruta crítica sin datos suficientes")
                for task in result["tasks"]:
                    print(f"  {task['name']}: {task['seconds']} s")
                if "baseline_selection" in result:
                    selection = result["baseline_selection"]
                    if selection.get("mode") == "history":
                        print(f"Referencia histórica: {len(selection['run_ids'])} muestras ({selection['status']})")
                    else:
                        print(f"Referencia fijada: {selection['id']}" if selection["id"] else
                              "No hay una referencia fijada anterior comparable")
                if "comparison" in result:
                    comparison = result["comparison"]
                    print(f"Referencia: {comparison['baseline_id']}")
                    for label, key in (("Tiempo total", "wall_delta_seconds"),
                                       ("Suma de tareas", "task_delta_seconds"),
                                       ("Ruta crítica", "critical_path_delta_seconds")):
                        delta = comparison[key]
                        print(f"{label}: {delta:+g} s" if delta is not None else f"{label}: sin datos comparables")
                    for task in comparison["tasks"]:
                        delta = task["delta_seconds"]
                        print(f"  {task['name']}: {delta:+g} s" if delta is not None
                              else f"  {task['name']}: sin datos comparables")
                if "budget" in result:
                    budget = result["budget"]
                    print(f"Presupuesto de regresión: {budget['status']} ({budget['max_regression_seconds']:g} s)")
                if "task_budget" in result:
                    budget = result["task_budget"]
                    print(f"Presupuesto por tarea: {budget['status']} ({budget['max_regression_seconds']:g} s)")
                    for task in budget["tasks"]:
                        if task["regressed"]:
                            print(f"  {task['name']}: {task['delta_seconds']:+g} s")
            if result.get("baseline_selection", {}).get("status") == "unavailable":
                return 2
            return budget_exit_code(*(result[key] for key in ("budget", "task_budget") if key in result))
        if args.command == "diagnose":
            result = diagnose_run(args.id, args.root)
            if args.json:
                _json(result)
            elif args.markdown:
                write_bytes(render_diagnosis(result, language=args.language).encode("utf-8"))
            elif args.language == "en":
                write_bytes(render_diagnosis_text(result).encode("utf-8"))
            else:
                print(f"Ejecución {result['run_id']}: {result['status']}")
                reason = interruption_description(result.get("interruption"), "es")
                if reason:
                    print("  Motivo de interrupción: " + reason)
                    for task in result.get("interruption_tasks", []):
                        print("    " + task["name"] + (" · " + ", ".join(task["paths"]) if task["paths"] and not task.get("files") else ""))
                        if task.get("reason") in ("dependency_changed", "dependency_unverifiable"):
                            print("      Dependencia modificada" if task["reason"] == "dependency_changed" else "      Dependencia sin verificar")
                        _print_fingerprint_details(task)
                if not result["issues"] and not reason:
                    print("Sin incidencias registradas")
                for issue in result["issues"]:
                    detail = issue.get("failure_kind", "")
                    if issue.get("returncode") is not None:
                        detail += f" (exit {issue['returncode']})"
                    if issue["status"] == "skipped":
                        detail = "causas: " + (", ".join(issue["causes"]) or "—")
                        if issue["causes_unresolved"]:
                            detail += " (incompleto)"
                    if issue["status"] == "not_recorded" and "prerequisite_failures" in issue:
                        failures = issue["prerequisite_failures"]
                        if failures or issue["prerequisites_unresolved"]:
                            detail = "requisitos previos fallidos o interrumpidos: " + (", ".join(failures) or "—")
                            if issue["prerequisites_unresolved"]:
                                detail += " (incompleto)"
                    print(f"  {issue['name']}: {issue['status']}" + (f" · {detail}" if detail else ""))
                    if issue["status"] == "failed":
                        if issue.get("details"):
                            print("    Detalles locales: " + json.dumps(issue["details"], ensure_ascii=True))
                        advice = {"missing_environment": "Comprueba las variables pass_env.",
                                  "unavailable_working_directory": "Comprueba que cwd exista y sea un directorio.",
                                  "unavailable_executable": "Comprueba el ejecutable y la ruta PATH.",
                                  "unavailable_file": "Comprueba los archivos de entrada y salida.",
                                  "unmatched_input_globs": "Comprueba los patrones de entrada y sus exclusiones.",
                                  "snapshot_changed": "Comprueba qué entradas cambiaron durante la tarea.",
                                  "timeout": "Revisa el tiempo límite de la tarea.",
                                  "task_deadline": "Revisa el tiempo total de la tarea y sus reintentos."}
                        if issue.get("failure_kind") in advice:
                            print("    " + advice[issue["failure_kind"]])
                        print(f"    runledger logs {result['run_id']} {issue['name']} --stream stderr")
            return 0
        if args.command == "stats":
            result = run_stats(args.root, limit=args.limit)
            if args.json:
                _json(result)
            elif args.markdown:
                write_bytes(render_stats(result, language=args.language).encode("utf-8"))
            else:
                print(f"Ejecuciones examinadas: {result['examined']}")
                for group in result["groups"]:
                    wall = group["wall_seconds"]
                    timeout = group["options"].get("run_timeout")
                    deadline = f" · límite {timeout:g} s" if timeout is not None else ""
                    print(f"{group['workflow']['file']} · {group['workflow']['sha256'][:8]} · "
                          f"{group['count']} muestras · mediana {wall['median']:g} s · p95 {wall['p95']:g} s{deadline}")
                    for name, durations in group["tasks"].items():
                        print(f"  {name} ({group['task_statuses'][name]}): "
                              f"mediana {durations['median']:g} s · p95 {durations['p95']:g} s")
                for reason, count in result["skipped"].items():
                    print(f"Omitidas: {count} ({reason})")
            return 0
        if args.command == "history":
            records = query_history(args.root, statuses=args.status, tasks=args.task, limit=args.limit, offset=args.offset)
            if args.json:
                _json(records)
            else:
                for record in records:
                    print(f"{record['id']}  {record['status']:11}  {record['started_at']}")
            return 0
        if args.command == "logs":
            if args.follow:
                for chunk in follow_task_log(args.id, args.task, args.root, args.stream):
                    write_bytes(chunk)
                    sys.stdout.flush()
                return 0
            task, paths = task_log_paths(args.id, args.task, args.root, args.stream)
            ranges = attempt_log_ranges(task, args.attempt) if args.attempt is not None else None
            if not paths:
                if task["status"] == "running":
                    print(f"La tarea {args.task} sigue en curso y sus registros aún no están disponibles.")
                    return 0
                print(f"La tarea {args.task} no guardó registros en esta ejecución (estado: {task['status']}).")
                return 0
            for stream, path in paths:
                if args.stream == "both":
                    write_bytes(f"--- {args.task}: {stream} ---\n".encode("ascii"))
                with path.open("rb") as source:
                    last_byte = b""
                    if ranges is not None:
                        start, end = ranges[stream]
                        if end > path.stat().st_size:
                            raise WorkflowError("El registro del intento está incompleto")
                        source.seek(start)
                        remaining = end - start
                    else:
                        remaining = path.stat().st_size if task["status"] == "running" else None
                    while remaining is None or remaining > 0:
                        chunk = source.read(64 * 1024 if remaining is None else min(64 * 1024, remaining))
                        if not chunk:
                            break
                        write_bytes(chunk)
                        last_byte = chunk[-1:]
                        if remaining is not None:
                            remaining -= len(chunk)
                    if args.stream == "both" and last_byte not in (b"", b"\n", b"\r"):
                        write_bytes(b"\n")
            return 0
        if args.command == "diff":
            result = compare_runs(args.before, args.after, args.root)
            if args.changed_only:
                result = changed_tasks_only(result)
            if args.json:
                _json(result)
            elif args.markdown:
                write_bytes(render_comparison(result, language=args.language).encode("utf-8"))
            else:
                print(f"{result['before']} -> {result['after']}")
                if not result["workflow"]["available"]:
                    print("Flujo sin datos suficientes")
                elif result["workflow"]["changed"]:
                    print("Flujo modificado")
                for task in result["tasks"]:
                    fields = ", ".join(task["fields"])
                    print(f"  {task['name']}: {task['change']}" + (f" ({fields})" if fields else ""))
            return 0
        if args.command == "verify":
            result = verify_run(args.id, args.root, inputs=args.inputs, workflow_file=args.workflow)
            if args.json:
                _json(result)
            else:
                print(result["run_id"], result["status"])
                for item in result["files"]:
                    print(f"  {item['path']}: {item['status']}")
                for item in result.get("inputs", []):
                    print(f"  Entrada {item['task']}: {item['path']}: {item['status']}")
                for name in result.get("unavailable_inputs", []):
                    print(f"  Entradas de {name}: sin datos suficientes")
                for issue in result.get("record_issues", []):
                    print(f"  Registro: {issue['code']}" + (f" ({issue['task']})" if "task" in issue else ""))
                if "reproducibility" in result:
                    check = result["reproducibility"]
                    print(f"  Reproducibilidad: {check['status']}" + (f" ({check['reason']})" if "reason" in check else ""))
                    for task in check["tasks"]:
                        print(f"    {task['name']}: {task['status']}" + (f" ({task['reason']})" if "reason" in task else ""))
                        _print_fingerprint_details(task)
            return 0 if result["status"] == "verified" else 1
        _json(show_run(args.id, args.root))
        return 0
    except BrokenPipeError:
        try:
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
                sys.stdout.flush()
        except (OSError, ValueError, AttributeError):
            pass
        return 1
    except (WorkflowError, OSError) as exc:
        if isinstance(exc, WorkflowError) and getattr(args, "language", "en") == "en" and english_message(exc):
            diagnostic = workflow_diagnostic(exc, language="en")
            print(f"runledger: {diagnostic['code']}: {diagnostic['message']}", file=sys.stderr)
            if diagnostic["location"] is not None:
                print(f"  {diagnostic['location']}", file=sys.stderr)
            return 2
        print(f"runledger: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("runledger: ejecución interrumpida", file=sys.stderr)
        return 130
