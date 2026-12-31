"use strict";

const byId = (id) => document.getElementById(id);
const labels = {
  succeeded: "Correcta", cached: "En caché", restored: "Restaurada",
  resumed: "Reanudada", failed: "Fallida", running: "En curso", interrupted: "Interrumpida", skipped: "Omitida",
  not_recorded: "Sin registro"
};
const interruptionLabels = {run_timeout: "Límite global agotado", cancel_requested: "Cancelación solicitada",
  abandoned_run: "Ejecución abandonada", workflow_changed: "El archivo del flujo cambió",
  outputs_changed: "Las salidas cambiaron antes de cerrar la ejecución",
  fingerprint_unverified: "No se pudieron verificar las huellas finales"};
const taskLabels = {
  read_data: "Leer datos", aggregate: "Agregar", check_quality: "Validar calidad", publish_report: "Publicar informe"
};
const reasonLabels = {
  hit: "Resultado reutilizado", forced: "Caché ignorada", missing_entry: "Sin resultado previo",
  disabled: "Caché desactivada", restored: "Salida restaurada"
};
let runs = [];
let token = "";
let isDemo = true;
let canRun = true;
let canAnalyze = false;
let stateLoaded = false;
let runningDemo = false;
let activeRunKey = "";
let targetNames = new Set();
let targetsReady = false;
let targetRequest = 0;
let planRequest = 0;
let planLoading = false;
let lastPlan = null;
let lastPlanQuery = null;
let planBaselineChoices = new Map();
let planResume = false;
let planImpact = false;
let selectedRun = null;
let selectedTask = null;
let logRequest = 0;
let comparisonRequest = 0;
let taskBudgetRequest = 0;
let impactRequest = 0;
let impactSelection = null;
let verifyRequest = 0;
let stateRequest = 0;
let historyOffset = 0;
let historyPage = {offset: 0, size: 30, has_more: false};
let compareChoices = new Map();
let autoTimer = null;
let refreshVisibleLogs = null;
let logView = null;
let lastStats = null;
let timelineRequest = 0;
let timelineKey = null;
let lastTimeline = null;
let timelineLoading = false;
let diagnosisRequest = 0;
let diagnosisKey = null;
let lastDiagnosis = null;
let estimateRequest = 0;
let estimateKey = null;
let lastEstimate = null;
let estimateLoading = false;
let doctorRequest = 0;
let lastDoctor = null;
let doctorLoading = false;

const changeLabels = {
  added: "Añadida", removed: "Eliminada", changed: "Cambió",
  unchanged: "Sin cambios", unknown: "Sin datos suficientes"
};
const fieldLabels = {
  status: "estado", fingerprint: "huella", outputs: "salidas", output_modes: "permisos de salida",
  blocked_by: "bloqueos", inputs: "entradas", input_modes: "permisos de entrada",
  returncode: "código de salida", failure_kind: "causa del fallo", attempts: "intentos",
  snapshot_changes: "campos modificados",
  dependencies: "dependencias", environment: "entorno", argv: "comando",
  executable: "ejecutable", platform: "plataforma", timeout: "tiempo límite",
  retries: "reintentos", retry_delay: "pausa entre reintentos", retry_codes: "códigos de reintento",
  require_input_globs: "patrones de entrada obligatorios",
  fingerprint_format: "formato de huella", targets: "tareas solicitadas", jobs: "paralelismo",
  total_timeout: "tiempo límite total", resources: "recursos",
  options: "opciones", selection: "selección por cambios", workflow_file: "archivo del flujo", task_dependencies: "dependencias de tareas"
};

const translations = {
  "Patrones sin archivos": "Input patterns matched no files",
  "patrones de entrada obligatorios": "required input patterns",
  "Grafo de dependencias": "Dependency graph",
  "Desplázate horizontalmente para ver más tareas.": "Scroll horizontally to see more tasks.",
  "Ejecución de referencia": "Baseline run", "Explicar cambios del plan": "Explain plan changes",
  "Comparando con la referencia…": "Comparing with baseline…", "Sin cambios de huella": "Fingerprint unchanged",
  "Huella diferente": "Fingerprint changed", "Comparación no disponible": "Comparison unavailable",
  "Tarea sin referencia": "Task absent from baseline", "Campos modificados": "Changed fields",
  "No se pudo explicar el plan.": "Could not explain the plan.",
  "Diagnosticar fallos": "Diagnose failures", "Consultando diagnóstico…": "Loading diagnosis…",
  "No se pudo consultar el diagnóstico.": "Diagnosis unavailable.", "Sin incidencias registradas": "No recorded issues",
  "Motivo de interrupción": "Run interruption",
  "Sin registro": "Not recorded", "Causas registradas": "Recorded causes", "Causas incompletas": "Incomplete causes",
  "Requisitos previos fallidos o interrumpidos": "Failed or interrupted prerequisites",
  "Código de salida": "Exit code", "Tiempo límite de tarea": "Task time limit", "Tiempo total de tarea": "Total task time limit",
  "Comando fallido": "Command failed",
  "Detalles locales": "Local details", "Variables": "Variables", "Archivos": "Files", "Campos": "Fields",
  "Archivo ausente": "Missing file", "No es un archivo": "Not a file",
  "Entradas modificadas": "Inputs changed", "Error del sistema": "System error", "Error de tarea": "Task error",
  "Entorno ausente": "Missing environment", "Archivo no disponible": "File unavailable", "Causa desconocida": "Unknown cause",
  "Solo fijadas": "Pinned only",
  "Límite global": "Run time limit",
  "Tareas forzadas": "Forced tasks",
  "Restauración": "Restore",
  "Continuar tras fallos": "Keep going",
  "Sí": "Yes",
  "No": "No",
  "Fijada": "Pinned",
  "No se pudo leer el índice de ejecuciones fijadas.": "Could not read the pinned runs index.",
  "Sin ejecuciones fijadas. Usa runledger pin para fijar una.": "No pinned runs. Use runledger pin to pin one.",
  "Comprobar reproducibilidad": "Check reproducibility", "Comprobando reproducibilidad…": "Checking reproducibility…",
  "Reproducibilidad": "Reproducibility", "Plan modificado": "Plan changed",
  "Archivo del flujo modificado": "Workflow file changed", "Archivo del flujo sin registrar": "Workflow file not recorded",
  "Dependencia modificada": "Dependency changed", "Huella modificada": "Fingerprint changed",
  "Dependencia sin verificar": "Dependency could not be verified",
  "Directorio de trabajo no disponible": "Working directory unavailable",
  "Datos insuficientes": "Insufficient data", "Coincide": "Matches", "Cambió": "Changed",
  "Sin datos suficientes": "Insufficient data",
  "Reproducibilidad comprobada": "Reproducibility verified", "Hay cambios en la ejecución": "Run has changed",
  "Detalles de archivos": "File details",
  "Línea temporal": "Task timeline", "Ver línea temporal": "View timeline",
  "Consulta el solapamiento de tareas de la ejecución seleccionada.": "Explore task overlap for the selected run.",
  "Cargando línea temporal…": "Loading timeline…", "No se pudo consultar la línea temporal.": "Timeline unavailable.",
  "Pico de tareas": "Peak tasks", "Tiempo ocupado": "Busy time", "Tiempo inactivo": "Idle time",
  "Historial de tareas incompleto": "Incomplete task history", "Sin intervalo": "No interval",
  "Estimar planificación": "Estimate schedule", "Estimar tiempos": "Estimate times",
  "Simula la ejecución con las duraciones de referencia y los recursos exclusivos.": "Simulate execution using baseline durations and exclusive resources.",
  "Calculando estimación…": "Calculating estimate…", "No se pudo calcular la estimación.": "Could not calculate the estimate.",
  "Tiempo estimado": "Estimated time", "Estimación no disponible": "Estimate unavailable",
  "Tiempo secuencial": "Serial time", "Aceleración": "Speedup", "Ruta crítica": "Critical path",
  "Comparar 1–16 trabajadores": "Compare 1–16 workers", "Ahorro anterior": "Saved vs previous",
  "Comparación de trabajadores": "Worker comparison",
  "Preparación del flujo": "Workflow readiness",
  "Comprobar requisitos": "Check prerequisites",
  "Comprueba los requisitos locales del flujo configurado sin ejecutar tareas.": "Check local prerequisites for the configured workflow without running tasks.",
  "Comprobando requisitos…": "Checking prerequisites…", "Flujo preparado": "Workflow ready",
  "Requisitos pendientes": "Prerequisites need attention", "No se pudo comprobar el flujo.": "Could not check the workflow.",
  "Variable de entorno ausente": "Missing environment variable", "Ejecutable ausente": "Missing executable",
  "Ejecutable no disponible": "Executable unavailable", "Patrón de entrada no disponible": "Input glob unavailable",
  "Patrón sin archivos": "Input pattern matched no files", "Flujo preparado con advertencias": "Workflow ready with warnings",
  "Entrada no es un archivo": "Input is not a file", "Entrada ausente": "Missing input",
  "Salida no es un archivo": "Output is not a file", "Directorio de salida no válido": "Invalid output parent",
  "Directorio de trabajo ausente": "Missing working directory", "Directorio de trabajo no válido": "Invalid working directory",
  "Carga por recurso": "Resource workload",
  "Descargar informe HTML": "Download HTML report",
  "different_workflow": "Workflow definition changed", "incomplete_measurements": "Incomplete measurements",
  "missing_fresh_tasks": "Selected tasks were missing or reused", "different_dependencies": "Dependencies changed",
  "RENDIMIENTO": "PERFORMANCE", "Tiempos históricos": "Historical timings",
  "Consultar tiempos": "Load timings", "Actualizar tiempos": "Refresh timings",
  "Resume las últimas 50 ejecuciones por flujo y condiciones de caché.": "Summarizes the latest 50 runs by workflow and cache conditions.",
  "Cargando tiempos…": "Loading timings…", "Sin mediciones comparables.": "No comparable measurements.",
  "No se pudieron cargar los tiempos.": "Could not load timings.", "muestras": "samples", "muestra": "sample",
  "Mediana": "Median", "Omitidas": "Skipped", "Trabajadores": "Workers", "reutilizadas": "reused",
  "Con reanudación": "Resume enabled",
  "Runledger · Panel local": "Runledger · Local dashboard",
  "Espacio de trabajo": "Workspace",
  "En local": "Local",
  "Idioma": "Language",
  "PROYECTO DE DEMOSTRACIÓN": "DEMO PROJECT",
  "Panel de ejecuciones": "Run dashboard",
  "Explora el flujo de tareas y el historial de resultados.": "Explore the task workflow and its execution history.",
  "Ejecutar flujo": "Run workflow",
  "Tarea final": "Target task", "Todas las tareas": "All tasks",
  "No se pudieron cargar las tareas del flujo.": "Could not load workflow tasks.",
  "Tarea no disponible": "Task unavailable",
  "Reanudar ejecución seleccionada": "Resume selected run",
  "Previsualizar reanudación": "Preview resume", "Plan de reanudación": "Resume plan",
  "Ejecutar tareas afectadas": "Run affected tasks", "Ninguna tarea afectada.": "No affected tasks.",
  "Previsualizar plan afectado": "Preview affected plan", "Plan de tareas afectadas": "Affected task plan",
  "Selección por cambios": "Change selection", "Rutas": "Paths",
  "Rondas posibles": "Possible rounds", "Ronda": "Round", "Recursos": "Resources",
  "Decisiones por tarea": "Task decisions",
  "Las rondas respetan dependencias y recursos. No consideran la caché ni las duraciones reales.": "Rounds respect dependencies and resources. They exclude cache decisions and actual durations.",
  "Previsualizar plan": "Preview plan", "Plan de ejecución": "Execution plan",
  "La previsión consulta archivos y caché sin ejecutar tareas.": "The preview checks files and cache without running tasks.",
  "Consultando plan…": "Loading plan…", "No se pudo consultar el plan.": "Could not load the plan.",
  "Se ejecutará": "Will run", "Pendiente de dependencias": "Depends on pending tasks", "Bloqueada": "Blocked",
  "Dependencia bloqueada": "Blocked dependency", "Dependencia pendiente": "Pending dependency",
  "La dependencia se ejecutará": "Dependency will run", "Directorio de trabajo ausente": "Missing working directory",
  "El directorio de trabajo no es un directorio": "Working directory is not a directory",
  "Ejecutable no disponible": "Executable unavailable", "Entorno ausente": "Missing environment",
  "Entrada no disponible": "Input unavailable", "Entrada de caché no válida": "Invalid cache entry",
  "Entrada de caché no legible": "Unreadable cache entry", "Salidas ausentes": "Missing outputs",
  "Salidas modificadas": "Changed outputs", "Salidas no legibles": "Unreadable outputs",
  "Sin dependencias": "No dependencies", "Depende de": "Depends on",
  "Cancelar ejecución": "Cancel run", "Cancelación solicitada.": "Cancellation requested.",
  "Ejecución interrumpida y guardada en el historial.": "Run interrupted and saved to history.",
  "Ejecución fallida y guardada en el historial.": "Run failed and saved to history.",
  "Ignorar caché": "Ignore cache",
  "Resumen de la ejecución seleccionada": "Selected run summary",
  "Estado": "Status",
  "Ejecución seleccionada": "Selected run",
  "Límite global agotado": "Run time limit reached", "Cancelación solicitada": "Cancellation requested",
  "El archivo del flujo cambió": "Workflow file changed",
  "Las salidas cambiaron antes de cerrar la ejecución": "Outputs changed before the run finished",
  "No se pudieron verificar las huellas finales": "Final task fingerprints could not be verified",
  "Ejecución abandonada": "Abandoned run",
  "Tareas": "Tasks",
  "En el flujo": "In workflow",
  "Caché": "Cache",
  "Resultados reutilizados": "Reused results",
  "Duración": "Duration",
  "Tiempo total": "Total time",
  "FLUJO": "WORKFLOW",
  "Dependencias": "Dependencies",
  "Selecciona una tarea para ver sus detalles.": "Select a task to see its details.",
  "Ejecutada": "Executed",
  "Fallida": "Failed",
  "INSPECCIÓN": "INSPECTION",
  "Detalle de tarea": "Task details",
  "REGISTRO": "RECORD",
  "Historial": "History",
  "Filtrar por estado": "Filter by status", "Todos los estados": "All statuses",
  "Siguiente": "Next", "Página anterior": "Previous", "Página": "Page", "Sin resultados para este estado.": "No runs match this status.",
  "Las selecciones se conservan al cambiar de página del historial.": "Selections are kept when you change history pages.",
  "El registro contiene datos incoherentes.": "The run record contains inconsistent data.",
  "Verificar archivos": "Verify files",
  "Actualizar": "Refresh",
  "Actualizar automáticamente": "Auto-refresh",
  "Ejecución": "Run",
  "Inicio": "Start",
  "CAMBIOS": "CHANGES",
  "Comparar ejecuciones": "Compare runs",
  "Elige dos ejecuciones para ver qué tareas, archivos o datos de ejecución cambiaron.": "Choose two runs to see which tasks, files or run settings changed.",
  "Anterior": "Before",
  "Posterior": "After",
  "Comparar": "Compare",
  "PLANIFICACIÓN": "PLANNING",
  "Impacto de cambios": "Change impact",
  "Consulta qué tareas podrían verse afectadas por archivos modificados, sin ejecutar el flujo.": "See which tasks could be affected by changed files without running the workflow.",
  "Rutas relativas, una por línea": "Relative paths, one per line",
  "Consultar impacto": "Check impact",
  "Detectar con Git": "Detect with Git",
  "Referencia Git": "Git reference",
  "Comparar con referencia": "Compare with reference",
  "src/datos.csv": "src/data.csv",
  "main o un identificador de commit": "main or a commit ID",
  "Runledger · Datos de demostración locales": "Runledger · Local demo data",
  "Correcta": "Succeeded",
  "En caché": "Cached",
  "Restaurada": "Restored",
  "Reanudada": "Resumed",
  "En curso": "Running",
  "Interrumpida": "Interrupted",
  "Omitida": "Skipped",
  "Leer datos": "Read data",
  "Agregar": "Aggregate",
  "Validar calidad": "Check quality",
  "Publicar informe": "Publish report",
  "Resultado reutilizado": "Result reused",
  "Caché ignorada": "Cache ignored",
  "Sin resultado previo": "No previous result",
  "Caché desactivada": "Cache disabled",
  "Salida restaurada": "Output restored",
  "Añadida": "Added",
  "Eliminada": "Removed",
  "Cambió": "Changed",
  "Sin cambios": "Unchanged",
  "Sin datos suficientes": "Insufficient data",
  "estado": "status",
  "huella": "fingerprint",
  "salidas": "outputs",
  "permisos de salida": "output permissions",
  "bloqueos": "blocks",
  "causa del fallo": "failure cause", "campos modificados": "changed fields",
  "código de salida": "exit code", "intentos": "attempts",
  "entradas": "inputs",
  "permisos de entrada": "input permissions",
  "dependencias": "dependencies",
  "entorno": "environment",
  "comando": "command",
  "ejecutable": "executable",
  "plataforma": "platform",
  "tiempo límite": "timeout",
  "reintentos": "retries",
  "pausa entre reintentos": "retry delay",
  "códigos de reintento": "retry codes",
  "formato de huella": "fingerprint format",
  "tareas solicitadas": "requested tasks",
  "paralelismo": "parallelism",
  "opciones": "options",
  "archivo del flujo": "workflow file", "dependencias de tareas": "task dependencies",
  "selección por cambios": "change selection",
  "Selecciona una ejecución del historial para ver el flujo.": "Select a run from history to see its workflow.",
  "Algunas dependencias no quedaron registradas en esta ejecución.": "Some dependencies were not recorded for this run.",
  "ETAPA ": "STAGE ",
  "Selecciona una tarea del grafo.": "Select a task in the graph.",
  "Sin registro": "Not recorded",
  "Ninguna": "None",
  "Bloqueada por": "Blocked by",
  "Archivos de salida": "Output files",
  "Ninguno": "None",
  "Intentos": "Attempts",
  "Correcto": "Succeeded",
  "Fallido": "Failed",
  "Tiempo agotado": "Timed out",
  "Interrumpido": "Interrupted",
  " · código ": " · code ",
  "Salida guardada de la tarea": "Saved task output",
  "Salida de tarea": "Task output",
  "Intento ": "Attempt ",
  "Todos": "All",
  "Actualizar salida": "Refresh output",
  "Cargando registros…": "Loading logs…",
  "No se pudieron cargar los registros.": "Could not load logs.",
  "La tarea sigue en curso.": "The task is still running.",
  "La tarea terminó. Actualiza el historial para ver su estado final.": "The task finished. Refresh history to see its final status.",
  "Resultado reutilizado de caché; no hay salida nueva.": "Result reused from cache. There is no new output.",
  "Los registros todavía no están disponibles.": "Logs are not available yet.",
  "No hay salida guardada para esta tarea en esta ejecución.": "No output was saved for this task in this run.",
  "Errores": "Errors",
  "Salida estándar": "Standard output",
  "(Sin salida)": "(No output)",
  "Se muestran los últimos 64 KB de la selección.": "Showing the last 64 KB of the selection.",
  " registro": " record",
  " registros": " records",
  "Todavía no hay ejecuciones. Ejecuta un flujo con Runledger y actualiza el historial.": "No runs yet. Run a workflow with Runledger and refresh history.",
  "Ver ejecución ": "View run ",
  "Comprobando entradas y salidas…": "Checking inputs and outputs…",
  "No se pudo verificar la ejecución.": "Could not verify the run.",
  "Archivos verificados": "Files verified",
  "Hay archivos que ya no coinciden": "Some files no longer match",
  "La ejecución está incompleta": "The run is incomplete",
  "Sin salidas registradas": "No recorded outputs",
  "Faltan datos para verificar": "Insufficient data to verify",
  "Ejecución ": "Run ",
  "Coincide": "Matches",
  "Ausente": "Missing",
  "No se pudo leer": "Could not read",
  "Entradas": "Inputs",
  "Salidas": "Outputs",
  "Sin datos de entradas · ": "No input data · ",
  "Se necesitan al menos dos ejecuciones.": "At least two runs are needed.",
  " tareas cambiaron · ": " tasks changed · ",
  " añadidas · ": " added · ",
  " eliminadas": " removed",
  "No hay datos suficientes para comparar el archivo del flujo.": "Insufficient data to compare workflow files.",
  "El archivo del flujo cambió.": "The workflow file changed.",
  "Datos de ejecución que cambiaron ": "Changed run settings ",
  "Tarea": "Task",
  "Cambio": "Change",
  "Detalle": "Details",
  "Procedencia incompleta": "Incomplete provenance",
  "Descargar comparación en Markdown": "Download comparison as Markdown",
  "Indica una referencia Git.": "Enter a Git reference.",
  "Indica al menos una ruta.": "Enter at least one path.",
  "Consultando impacto…": "Checking impact…",
  "No se pudo consultar el impacto.": "Could not check impact.",
  " tareas potencialmente afectadas": " potentially affected tasks",
  "El archivo del flujo cambió. Se incluyen todas las tareas seleccionadas.": "The workflow file changed. All selected tasks are included.",
  "entrada ": "input ",
  "salida ": "output ",
  "depende de ": "depends on ",
  "flujo modificado": "workflow changed",
  "Sin declaración en el flujo · ": "Not declared in workflow · ",
  "No se pudo cargar el historial.": "Could not load history.",
  "PROYECTO LOCAL · ": "LOCAL PROJECT · ",
  "Consulta las ejecuciones y dependencias de tu proyecto en modo de solo lectura.": "View project runs and dependencies in read-only mode.",
  "Runledger · Proyecto local de solo lectura": "Runledger · Read-only local project",
  "Consulta y ejecuta el flujo configurado de tu proyecto.": "View and run your configured project workflow.",
  "Runledger · Proyecto local": "Runledger · Local project",
  "El historial se actualiza cada 3 segundos mientras esta pestaña está visible.": "History refreshes every 3 seconds while this tab is visible.",
  "No se pudo actualizar. Se volverá a intentar.": "Refresh failed. Retrying shortly.",
  "Comparando ejecuciones…": "Comparing runs…",
  "No se pudieron comparar las ejecuciones.": "Could not compare runs.",
  "Aumento máximo por tarea (s)": "Maximum increase per task (s)",
  "Comprobar presupuesto": "Check budget", "Comprobando presupuesto…": "Checking budget…",
  "Dentro del presupuesto": "Within budget", "Presupuesto superado": "Budget exceeded",
  "Presupuesto no disponible": "Budget unavailable", "No se pudo comparar el presupuesto": "Could not compare the budget",
  "Flujos distintos": "Different workflow files", "Flujo sin identificar": "Workflow identity missing",
  "Mediciones incompletas": "Incomplete measurements", "Tareas distintas": "Different tasks",
  "Dependencias distintas": "Different dependencies", "Opciones distintas": "Different execution options",
  "Opciones sin registrar": "Execution options missing", "Estados distintos": "Different task outcomes",
  "La ejecución falló.": "The run failed.",
  "Ejecución completada y guardada en el historial.": "Run completed and saved to history.",
  "tiempo límite total": "total timeout", "recursos": "resources",
  "Ejecutando…": "Running…",
  "Ruta crítica": "Critical path",
  "Cambio de tiempo total": "Wall time change",
  "Cambio de ruta crítica": "Critical path change",
  "Cambio de duración": "Duration change"
};

let locale = "en";
try {
  const saved = localStorage.getItem("runledger-language");
  if (saved === "en" || saved === "es") locale = saved;
} catch (_) {}
function tr(value) {
  return locale === "en" ? (translations[value] ?? value) : value;
}
function applyLocale() {
  document.documentElement.lang = locale;
  for (const item of document.querySelectorAll("[data-i18n]")) item.textContent = tr(item.dataset.i18n);
  for (const [selector, attribute, key] of [
    ["[data-i18n-aria]", "aria-label", "i18nAria"],
    ["[data-i18n-placeholder]", "placeholder", "i18nPlaceholder"]
  ]) {
    for (const item of document.querySelectorAll(selector)) item.setAttribute(attribute, tr(item.dataset[key]));
  }
  byId("language").value = locale;
}

function element(tag, className, value) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (value !== undefined) item.textContent = value;
  return item;
}

function statusClass(status) {
  if (status === "cached" || status === "restored" || status === "resumed") return "cached";
  if (status === "failed" || status === "interrupted") return "failed";
  return status === "succeeded" ? "success" : "";
}

function badge(status) {
  return element("span", "badge " + statusClass(status), tr(labels[status] || status));
}

function duration(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  if (seconds < 1) return Math.round(seconds * 1000) + " ms";
  if (seconds < 60) return seconds.toFixed(2) + " s";
  return Math.floor(seconds / 60) + " min " + Math.round(seconds % 60) + " s";
}

function renderStats(result) {
  const target = byId("stats-result");
  target.replaceChildren();
  if (!result.groups.length) target.append(element("p", "log-empty", tr("Sin mediciones comparables.")));
  for (const group of result.groups) {
    const card = element("article", "stats-card");
    card.append(element("h3", "stats-title", group.workflow.file + " · " + group.workflow.sha256.slice(0, 8)));
    const reused = Object.values(group.task_statuses).filter((status) => ["cached", "restored", "resumed"].includes(status)).length;
    const resume = group.options.resume ? ` · ${tr("Con reanudación")}` : "";
    card.append(element("p", "log-note", `${group.count} ${tr(group.count === 1 ? "muestra" : "muestras")} · ${tr("Trabajadores")} ${group.jobs} · ${reused} ${tr("reutilizadas")}${resume}`));
    const options = group.options;
    const yesNo = (value) => tr(value ? "Sí" : "No");
    const conditions = [`${tr("Caché")} ${yesNo(options.use_cache)}`, `${tr("Restauración")} ${yesNo(options.restore)}`,
      `${tr("Continuar tras fallos")} ${yesNo(options.keep_going)}`];
    if (options.run_timeout != null) conditions.push(`${tr("Límite global")} ${duration(options.run_timeout)}`);
    if (options.force?.length) conditions.push(`${tr("Tareas forzadas")} ${options.force.join(", ")}`);
    card.append(element("p", "log-note", conditions.join(" · ")));
    const metrics = element("div", "timing-deltas");
    for (const [label, values] of [["Tiempo total", group.wall_seconds], ["Ruta crítica", group.critical_path_seconds]]) {
      metrics.append(element("span", "", `${tr(label)} · ${tr("Mediana")} ${duration(values.median)} · p95 ${duration(values.p95)}`));
    }
    card.append(metrics);
    const details = element("details", "stats-details");
    details.append(element("summary", "", tr("Tareas")));
    const list = element("ul", "impact-list");
    for (const [name, values] of Object.entries(group.tasks)) {
      list.append(element("li", "", `${name} · ${tr(labels[group.task_statuses[name]] || group.task_statuses[name])} · ` +
        `${tr("Mediana")} ${duration(values.median)} · p95 ${duration(values.p95)}`));
    }
    details.append(list);
    card.append(details);
    target.append(card);
  }
  const skipped = Object.values(result.skipped).reduce((sum, count) => sum + count, 0);
  if (skipped) target.append(element("p", "log-note", `${tr("Omitidas")} · ${skipped}`));
}

function runDuration(run) {
  if (!run.started_at || (!run.finished_at && run.status !== "running")) return null;
  return Math.max(0, ((run.finished_at ? Date.parse(run.finished_at) : Date.now()) - Date.parse(run.started_at)) / 1000);
}

function dateLabel(value) {
  if (!value || Number.isNaN(Date.parse(value))) return "—";
  return new Intl.DateTimeFormat(locale, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"
  }).format(new Date(value));
}

function currentRun() {
  return runs.find((run) => run.id === selectedRun) || runs[0];
}

function renderTimeline(result) {
  const target = byId("timeline-result");
  target.replaceChildren();
  const metrics = element("div", "timing-deltas");
  if (result.complete) {
    for (const [label, value] of [["Pico de tareas", result.peak_tasks], ["Tiempo ocupado", duration(result.busy_seconds)],
      ["Tiempo inactivo", duration(result.idle_seconds)]]) metrics.append(element("span", "", tr(label) + " · " + value));
    target.append(metrics);
  } else target.append(element("p", "log-note", tr("Historial de tareas incompleto")));
  for (const task of result.tasks) {
    const row = element("div", "timeline-row");
    const button = element("button", "timeline-task", isDemo && taskLabels[task.name] ? tr(taskLabels[task.name]) : task.name);
    button.type = "button";
    button.dataset.name = task.name;
    button.setAttribute("aria-pressed", String(task.name === selectedTask));
    button.addEventListener("click", () => {
      selectedTask = task.name;
      renderGraph(currentRun());
      renderDetail(currentRun());
      for (const node of target.querySelectorAll(".timeline-task")) node.setAttribute("aria-pressed", String(node.dataset.name === selectedTask));
    });
    const track = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    track.setAttribute("class", "timeline-track");
    track.setAttribute("viewBox", "0 0 1000 18");
    track.setAttribute("preserveAspectRatio", "none");
    track.setAttribute("aria-hidden", "true");
    const rect = (className, x, width) => {
      const shape = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      for (const [key, value] of Object.entries({class: className, x, y: 1, width, height: 16, rx: 5})) shape.setAttribute(key, value);
      return shape;
    };
    track.append(rect("track", 0, 1000));
    const start = task.start_seconds, end = task.end_seconds, wall = result.wall_seconds;
    if (start !== null && end !== null && wall > 0) {
      const x = Math.min(999, Math.max(0, start / wall * 1000));
      const width = Math.min(1000 - x, Math.max(1, (end - start) / wall * 1000));
      track.append(rect("interval " + statusClass(task.status), x, width));
    }
    const span = start !== null && end !== null ? duration(start) + " – " + duration(end) : tr("Sin intervalo");
    row.append(button, track, element("span", "timeline-span", span));
    target.append(row);
  }
}

function syncTimeline(run) {
  const key = run ? run.id + ":" + run.status : null;
  if (key !== timelineKey) {
    timelineKey = key;
    timelineRequest++;
    timelineLoading = false;
    lastTimeline = null;
    byId("timeline-result").replaceChildren();
  } else if (lastTimeline) renderTimeline(lastTimeline);
  byId("timeline-button").disabled = !run || run.status === "running" || timelineLoading;
}

function renderEstimate(result) {
  const target = byId("estimate-result");
  target.replaceChildren();
  if (result.status !== "estimated") {
    const reasons = {different_workflow: "different_workflow", incomplete_measurements: "incomplete_measurements",
      missing_fresh_tasks: "missing_fresh_tasks", different_dependencies: "different_dependencies"};
    target.append(element("p", "log-note", tr("Estimación no disponible") + " · " + tr(reasons[result.reason] || result.reason || "")));
    return;
  }
  if (Array.isArray(result.points)) {
    target.append(element("p", "log-note", tr("Comparación de trabajadores")));
    const maximum = Math.max(0, ...result.points.map((point) => point.estimated_seconds));
    for (const point of result.points) {
      const row = element("div", "timeline-row scaling-row");
      row.append(element("span", "timeline-task", point.jobs + " · " + tr("Trabajadores")));
      const track = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      for (const [key, value] of Object.entries({class: "timeline-track", viewBox: "0 0 1000 18",
        preserveAspectRatio: "none", "aria-hidden": "true"})) track.setAttribute(key, value);
      const rect = (className, width) => {
        const shape = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        for (const [key, value] of Object.entries({class: className, x: 0, y: 1, width, height: 16, rx: 5})) shape.setAttribute(key, value);
        return shape;
      };
      track.append(rect("track", 1000));
      if (maximum > 0) track.append(rect("interval", point.estimated_seconds / maximum * 1000));
      const details = [duration(point.estimated_seconds)];
      if (point.speedup !== null) details.push(point.speedup.toFixed(2) + "×");
      if (point.saved_seconds !== null) details.push(tr("Ahorro anterior") + " " + duration(point.saved_seconds));
      row.append(track, element("span", "timeline-span", details.join(" · ")));
      target.append(row);
    }
    return;
  }
  target.append(element("p", "log-note", tr("Tiempo estimado") + " · " + duration(result.estimated_seconds)));
  if (Array.isArray(result.critical_path)) {
    const metrics = element("div", "timing-deltas");
    metrics.append(element("span", "", tr("Tiempo secuencial") + " · " + duration(result.serial_seconds)));
    if (result.speedup !== null) metrics.append(element("span", "", tr("Aceleración") + " · " + result.speedup.toFixed(2) + "×"));
    const path = result.critical_path.map((name) => isDemo && taskLabels[name] ? tr(taskLabels[name]) : name).join(" → ");
    metrics.append(element("span", "", tr("Ruta crítica") + " · " + duration(result.critical_path_seconds) + " · " + path));
    for (const [name, seconds] of Object.entries(result.resource_seconds || {})) {
      metrics.append(element("span", "", tr("Carga por recurso") + " · " + name + " · " + duration(seconds)));
    }
    target.append(metrics);
  }
  for (const task of result.tasks) {
    const row = element("div", "timeline-row");
    const name = isDemo && taskLabels[task.name] ? tr(taskLabels[task.name]) : task.name;
    row.append(element("span", "timeline-task", name));
    const track = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    track.setAttribute("class", "timeline-track");
    track.setAttribute("viewBox", "0 0 1000 18");
    track.setAttribute("preserveAspectRatio", "none");
    track.setAttribute("aria-hidden", "true");
    const rect = (className, x, width) => {
      const shape = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      for (const [key, value] of Object.entries({class: className, x, y: 1, width, height: 16, rx: 5})) shape.setAttribute(key, value);
      return shape;
    };
    track.append(rect("track", 0, 1000));
    if (result.estimated_seconds > 0) {
      const x = Math.min(999, Math.max(0, task.start_seconds / result.estimated_seconds * 1000));
      const width = Math.min(1000 - x, Math.max(1, (task.finish_seconds - task.start_seconds) / result.estimated_seconds * 1000));
      track.append(rect("interval", x, width));
    }
    row.append(track, element("span", "timeline-span", duration(task.start_seconds) + " – " + duration(task.finish_seconds)));
    target.append(row);
  }
}

function resetEstimate() {
  estimateRequest++;
  estimateLoading = false;
  lastEstimate = null;
  byId("estimate-result").replaceChildren();
}

function syncEstimate(run) {
  const key = run ? run.id + ":" + run.status : null;
  if (key !== estimateKey) { estimateKey = key; resetEstimate(); }
  else if (lastEstimate) renderEstimate(lastEstimate);
  byId("estimate-button").disabled = !canAnalyze || !run || run.status !== "succeeded" || estimateLoading;
  byId("scaling-button").disabled = byId("estimate-button").disabled;
}

async function requestEstimate(scaling = false) {
  const run = currentRun();
  if (!canAnalyze || !run || run.status !== "succeeded") return;
  const request = ++estimateRequest;
  const target = byId("estimate-result"), button = byId("estimate-button");
  estimateLoading = true;
  lastEstimate = null;
  button.disabled = true;
  byId("scaling-button").disabled = true;
  target.replaceChildren(element("p", "log-note", tr("Calculando estimación…")));
  try {
    const options = scaling ? {run: run.id, scale_to: "16"} : {run: run.id, jobs: byId("estimate-jobs").value};
    const response = await fetch("/api/estimate?" + new URLSearchParams(options).toString());
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== estimateRequest) return;
    lastEstimate = result;
    renderEstimate(result);
  } catch (_) {
    if (request === estimateRequest) target.replaceChildren(element("p", "log-note", tr("No se pudo calcular la estimación.")));
  } finally {
    if (request === estimateRequest) { estimateLoading = false; button.disabled = false; byId("scaling-button").disabled = false; }
  }
}

const failureLabels = {
  unmatched_input_globs: "Patrones sin archivos",
  task_deadline: "Tiempo total de tarea", timeout: "Tiempo límite de tarea", snapshot_changed: "Entradas modificadas",
  exit_code: "Comando fallido", os_error: "Error del sistema", task_error: "Error de tarea",
  missing_environment: "Entorno ausente", unavailable_file: "Archivo no disponible",
  unavailable_executable: "Ejecutable no disponible", unavailable_working_directory: "Directorio de trabajo no disponible", unknown: "Causa desconocida"
};

function syncDiagnosis(run) {
  const key = run ? run.id + ":" + run.status : null;
  const button = byId("diagnose-button");
  if (key !== diagnosisKey) {
    diagnosisKey = key;
    diagnosisRequest++;
    lastDiagnosis = null;
    byId("diagnose-result").replaceChildren();
    button.disabled = !run || !["failed", "interrupted"].includes(run.status);
  } else if (lastDiagnosis) renderDiagnosis(lastDiagnosis);
}

function renderDiagnosis(result) {
  const target = byId("diagnose-result");
  target.replaceChildren();
  const reason = interruptionLabels[result.interruption];
  if (reason) {
    target.append(element("p", "log-note", tr("Motivo de interrupción") + " · " + tr(reason)));
    for (const task of result.interruption_tasks || []) {
      target.append(element("p", "log-note", task.name + (task.paths.length && !task.files?.length ? " · " + task.paths.join(", ") : "")));
      if (task.variables?.length) target.append(element("p", "log-note", tr("Variables") + " · " + task.variables.join(", ")));
      if (task.patterns?.length) target.append(element("p", "log-note", tr("Patrones sin archivos") + " · " + task.patterns.join(", ")));
      if (task.dependencies?.length) target.append(element("p", "log-note", tr("Dependencias") + " · " + task.dependencies.join(", ")));
      for (const file of task.files || []) target.append(element("p", "log-note", file.path + " · " + tr(file.code === "input_missing" ? "Archivo ausente" : "No es un archivo")));
      if (task.directory_status) target.append(element("p", "log-note", tr(task.directory_status === "missing" ? "Directorio de trabajo ausente" : "Directorio de trabajo no válido") + (task.directory ? " · " + task.directory : "")));
      if (task.reason === "unavailable_executable" || task.executable_unavailable) target.append(element("p", "log-note", tr("Ejecutable no disponible") + (task.executable ? " · " + task.executable : "")));
      if (task.reason === "dependency_changed" || task.reason === "dependency_unverifiable") {
        target.append(element("p", "log-note", tr(task.reason === "dependency_changed" ? "Dependencia modificada" : "Dependencia sin verificar")));
      }
    }
  }
  if (!result.issues.length && !reason) target.append(element("p", "log-note", tr("Sin incidencias registradas")));
  for (const issue of result.issues) {
    const row = element("div", "diagnosis-issue");
    const status = issue.status === "not_recorded" ? tr("Sin registro") : tr(labels[issue.status] || issue.status);
    const detail = issue.failure_kind ? tr(failureLabels[issue.failure_kind] || failureLabels.unknown) : "";
    row.append(element("p", "timeline-task", issue.name + " · " + status + (detail ? " · " + detail : "")
      + (issue.returncode != null ? " · " + tr("Código de salida") + " " + issue.returncode : "")));
    if (issue.details) {
      const details = issue.details;
      const values = details.variables ? tr("Variables") + " · " + details.variables.join(", ")
        : details.executable ? tr("Ejecutable no disponible") + " · " + details.executable
        : details.files ? tr("Archivos") + " · " + details.files.map((file) => file.path + " ("
          + tr(file.code === "input_missing" ? "Archivo ausente" : "No es un archivo") + ")").join(", ")
        : details.fields ? tr("Campos") + " · " + details.fields.join(", ") : "";
      if (values) row.append(element("p", "log-note", tr("Detalles locales") + " · " + values));
      if (details.patterns?.length) row.append(element("p", "log-note", tr("Patrones sin archivos") + " · " + details.patterns.join(", ")));
      if (details.directory_status) row.append(element("p", "log-note", tr(details.directory_status === "missing" ? "Directorio de trabajo ausente" : "Directorio de trabajo no válido") + (details.directory ? " · " + details.directory : "")));
      if (details.paths?.length) row.append(element("p", "log-note", tr("Archivos") + " · " + details.paths.join(", ")));
      for (const [name, paths] of Object.entries(details.dependencies || {})) {
        row.append(element("p", "log-note", tr("Dependencias") + " · " + name + " · " + paths.join(", ")));
      }
    }
    if (issue.status === "skipped") {
      row.append(element("p", "log-note", tr("Causas registradas") + " · " + (issue.causes.join(", ") || "—")
        + (issue.causes_unresolved ? " · " + tr("Causas incompletas") : "")));
    }
    if (issue.status === "not_recorded" && (issue.prerequisite_failures?.length || issue.prerequisites_unresolved)) {
      row.append(element("p", "log-note", tr("Requisitos previos fallidos o interrumpidos") + " · "
        + (issue.prerequisite_failures.join(", ") || "—")
        + (issue.prerequisites_unresolved ? " · " + tr("Causas incompletas") : "")));
    }
    if (issue.status === "failed" || issue.status === "interrupted") {
      const link = element("button", "secondary", issue.name);
      link.type = "button";
      link.addEventListener("click", () => {
        const run = currentRun();
        if (!run?.tasks.some((task) => task.name === issue.name)) return;
        selectedTask = issue.name;
        renderGraph(run);
        renderDetail(run);
        byId("task-detail").scrollIntoView({block: "nearest"});
      });
      row.append(link);
    }
    target.append(row);
  }
}

async function requestDiagnosis() {
  const run = currentRun();
  if (!run || !["failed", "interrupted"].includes(run.status)) return;
  const request = ++diagnosisRequest, target = byId("diagnose-result"), button = byId("diagnose-button");
  lastDiagnosis = null;
  button.disabled = true;
  target.replaceChildren(element("p", "log-note", tr("Consultando diagnóstico…")));
  try {
    const response = await fetch("/api/diagnose?" + new URLSearchParams({run: run.id}));
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== diagnosisRequest) return;
    lastDiagnosis = result;
    renderDiagnosis(result);
  } catch (_) {
    if (request === diagnosisRequest) target.replaceChildren(element("p", "log-note", tr("No se pudo consultar el diagnóstico.")));
  } finally {
    if (request === diagnosisRequest) button.disabled = false;
  }
}

async function requestTimeline() {
  const run = currentRun();
  if (!run || run.status === "running") return;
  const request = ++timelineRequest;
  const target = byId("timeline-result"), button = byId("timeline-button");
  timelineLoading = true;
  lastTimeline = null;
  button.disabled = true;
  target.replaceChildren(element("p", "log-note", tr("Cargando línea temporal…")));
  try {
    const response = await fetch("/api/timeline?" + new URLSearchParams({run: run.id}).toString());
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== timelineRequest) return;
    lastTimeline = result;
    renderTimeline(result);
  } catch (_) {
    if (request === timelineRequest) target.replaceChildren(element("p", "log-note", tr("No se pudo consultar la línea temporal.")));
  } finally {
    if (request === timelineRequest) { timelineLoading = false; button.disabled = false; }
  }
}

function selectRun(id) {
  resetPlan();
  selectedRun = id;
  selectedTask = null;
  resetVerification();
  render();
}

function renderMetrics(run) {
  byId("metric-status").textContent = run ? tr(labels[run.status] || run.status) : "—";
  byId("metric-status-detail").textContent = tr(run?.status === "interrupted" && interruptionLabels[run.interruption]
    ? interruptionLabels[run.interruption] : "Ejecución seleccionada");
  if (run?.status === "interrupted" && run.interruption === "outputs_changed") {
    const outputs = Object.entries(run.changed_outputs || {}).map(([name, paths]) => name + " · " + paths.join(", "));
    if (outputs.length) byId("metric-status-detail").textContent += " · " + outputs.join("; ");
  }
  if (run?.status === "interrupted" && run.interruption === "fingerprint_unverified") {
    const checks = (run.fingerprint_checks || []).filter((check) => check.paths?.length)
      .map((check) => check.name + " · " + check.paths.join(", "));
    if (checks.length) byId("metric-status-detail").textContent += " · " + checks.join("; ");
  }
  byId("metric-tasks").textContent = run ? run.tasks.length : "—";
  byId("metric-cache").textContent = run ? run.tasks.filter((task) => statusClass(task.status) === "cached").length : "—";
  byId("metric-time").textContent = run ? duration(runDuration(run)) : "—";
}

function updateGraphScroll() {
  const viewport = byId("graph-viewport");
  const hint = byId("graph-scroll-hint");
  const overflow = Boolean(currentRun()?.tasks?.length && viewport.scrollWidth > viewport.clientWidth + 1);
  hint.hidden = !overflow;
  viewport.tabIndex = overflow ? 0 : -1;
  if (overflow) viewport.setAttribute("aria-describedby", "graph-scroll-hint");
  else viewport.removeAttribute("aria-describedby");
}

function drawEdges() {
  const canvas = byId("graph");
  const svg = byId("edges");
  const bounds = canvas.getBoundingClientRect();
  svg.replaceChildren();
  svg.setAttribute("viewBox", "0 0 " + bounds.width + " " + bounds.height);
  const run = currentRun();
  if (!run) return;
  const nodes = new Map(Array.from(byId("stages").querySelectorAll(".node")).map((node) => [node.dataset.name, node]));
  for (const task of run.tasks) {
    const target = nodes.get(task.name);
    if (!target) continue;
    for (const dependency of task.dependencies || []) {
      const source = nodes.get(dependency);
      if (!source) continue;
      const a = source.getBoundingClientRect();
      const b = target.getBoundingClientRect();
      const x1 = a.right - bounds.left, y1 = a.top + a.height / 2 - bounds.top;
      const x2 = b.left - bounds.left, y2 = b.top + b.height / 2 - bounds.top;
      const middle = (x1 + x2) / 2;
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", "M " + x1 + " " + y1 + " C " + middle + " " + y1 + ", " + middle + " " + y2 + ", " + x2 + " " + y2);
      svg.append(path);
    }
  }
}

function renderGraph(run) {
  const stages = byId("stages");
  stages.replaceChildren();
  byId("graph-run").textContent = run ? run.id.slice(0, 8) : "—";
  const critical = byId("critical-path");
  const path = run?.critical_path;
  critical.hidden = !path;
  critical.textContent = path ? tr("Ruta crítica") + " · " + duration(path.seconds) + " · " +
    path.tasks.map((name) => isDemo && taskLabels[name] ? tr(taskLabels[name]) : name).join(" → ") : "";
  const criticalTasks = new Set(path?.tasks || []);
  requestAnimationFrame(updateGraphScroll);
  if (!run) {
    stages.append(element("p", "empty", tr("Selecciona una ejecución del historial para ver el flujo.")));
    return;
  }
  const depths = new Map();
  const groups = [];
  for (const task of run.tasks) {
    const depth = (task.dependencies || []).reduce((value, dep) => Math.max(value, (depths.get(dep) ?? -1) + 1), 0);
    depths.set(task.name, depth);
    (groups[depth] ||= []).push(task);
  }
  byId("graph-description").textContent = run.tasks.some((task) => task.dependencies === null)
    ? tr("Algunas dependencias no quedaron registradas en esta ejecución.")
    : tr("Selecciona una tarea para ver sus detalles.");
  if (!run.tasks.some((task) => task.name === selectedTask)) selectedTask = run.tasks.at(-1)?.name;
  groups.forEach((group, index) => {
    const stage = element("div", "stage");
    stage.append(element("span", "stage-label", tr("ETAPA ") + String(index + 1).padStart(2, "0")));
    for (const task of group) {
      const button = element("button", criticalTasks.has(task.name) ? "node critical-node" : "node");
      button.type = "button";
      button.dataset.name = task.name;
      button.setAttribute("aria-pressed", String(task.name === selectedTask));
      button.append(element("span", "node-name", isDemo && taskLabels[task.name] ? tr(taskLabels[task.name]) : task.name));
      const status = element("span", "node-status");
      status.append(element("i", "dot " + statusClass(task.status)), document.createTextNode(tr(labels[task.status] || task.status)));
      button.append(status);
      button.addEventListener("click", () => {
        selectedTask = task.name;
        for (const node of stages.querySelectorAll(".node")) node.setAttribute("aria-pressed", String(node.dataset.name === selectedTask));
        for (const node of byId("timeline-result").querySelectorAll(".timeline-task")) node.setAttribute("aria-pressed", String(node.dataset.name === selectedTask));
        renderDetail(run);
      });
      stage.append(button);
    }
    stages.append(stage);
  });
  requestAnimationFrame(drawEdges);
}

function renderDetail(run) {
  const detail = byId("task-detail");
  rememberLogScroll(detail.querySelector(".task-logs"));
  refreshVisibleLogs = null;
  detail.replaceChildren();
  const task = run?.tasks.find((item) => item.name === selectedTask);
  if (!task) {
    detail.append(element("p", "empty", tr("Selecciona una tarea del grafo.")));
    return;
  }
  detail.append(element("div", "detail-name", task.name), badge(task.status));
  const list = element("dl", "detail-list");
  for (const [label, value] of [
    [tr("Duración"), duration(task.elapsed_seconds)],
    [tr("Caché"), tr(reasonLabels[task.cache_reason] || task.cache_reason || "—")],
    [tr("Dependencias"), task.dependencies === null ? tr("Sin registro") : task.dependencies.length ? task.dependencies.join(", ") : tr("Ninguna")],
    [tr("Bloqueada por"), task.blocked_by?.join(", ") || "—"],
    [tr("Archivos de salida"), task.outputs.join(", ") || tr("Ninguno")]
  ]) {
    const row = element("div");
    row.append(element("dt", "", tr(label)), element("dd", "", value));
    list.append(row);
  }
  detail.append(list);
  if (task.attempts?.length) {
    const section = element("section", "task-attempts");
    section.append(element("h3", "task-logs-title", tr("Intentos")));
    const attemptLabels = {succeeded: tr("Correcto"), failed: tr("Fallido"), timeout: tr("Tiempo agotado"), interrupted: tr("Interrumpido")};
    const items = element("ol", "attempt-list");
    for (const attempt of task.attempts) {
      const code = attempt.returncode === null ? "" : tr(" · código ") + attempt.returncode;
      items.append(element("li", "", `${attempt.number}. ${tr(attemptLabels[attempt.status] || attempt.status)}${code} · ${duration(attempt.elapsed_seconds)}`));
    }
    section.append(items);
    detail.append(section);
  }
  showTaskLogs(run, task, detail);
}

function rememberLogScroll(panel) {
  if (!panel || !logView) return;
  for (const output of panel.querySelectorAll("pre[data-stream]")) {
    logView.positions.set(output.dataset.stream, {
      top: output.scrollTop, left: output.scrollLeft,
      bottom: output.scrollHeight - output.clientHeight - output.scrollTop <= 4,
    });
  }
}

function showTaskLogs(run, task, detail, attempt = undefined) {
  const key = run.id + ":" + task.name;
  if (!logView || logView.key !== key) logView = {key, attempt: null, positions: new Map()};
  if (attempt === undefined) attempt = logView.attempt;
  if (attempt !== logView.attempt) {
    logView.attempt = attempt;
    logView.positions.clear();
  }
  const panel = element("section", "task-logs");
  panel.setAttribute("aria-label", tr("Salida guardada de la tarea"));
  function header() {
    const heading = element("div", "log-controls");
    heading.append(element("h3", "task-logs-title", tr("Salida de tarea")));
    if (task.attempts?.length) {
      const label = element("label", "log-select-label", tr("Intento "));
      const select = element("select");
      const all = element("option", "", tr("Todos"));
      all.value = "";
      select.append(all);
      for (const item of task.attempts) {
        const option = element("option", "", String(item.number));
        option.value = String(item.number);
        select.append(option);
      }
      select.value = attempt === null ? "" : String(attempt);
      select.addEventListener("change", () => {
        rememberLogScroll(panel);
        panel.remove();
        showTaskLogs(run, task, detail, select.value ? Number(select.value) : null);
      });
      label.append(select);
      heading.append(label);
    }
    if (task.status === "running") {
      const refresh = element("button", "secondary", tr("Actualizar salida"));
      refresh.type = "button";
      refresh.addEventListener("click", () => fetchLogs());
      heading.append(refresh);
    }
    return heading;
  }
  const content = element("div", "log-content");
  const feedback = element("p", "log-note");
  content.append(element("p", "log-empty", tr("Cargando registros…")));
  panel.append(header(), feedback, content);
  detail.append(panel);
  const params = new URLSearchParams({run: run.id, task: task.name});
  if (attempt !== null) params.set("attempt", String(attempt));
  let pending = false, previous = null;
  async function fetchLogs(automatic = false) {
    if (pending || !panel.isConnected) return;
    pending = true;
    const request = ++logRequest;
    try {
      const response = await fetch("/api/logs?" + params.toString());
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || tr("No se pudieron cargar los registros."));
      if (!panel.isConnected || request !== logRequest || (automatic && !byId("auto-refresh").checked)) return;
      feedback.textContent = result.status === "running" ? tr("La tarea sigue en curso.")
        : task.status === "running" ? tr("La tarea terminó. Actualiza el historial para ver su estado final.") : "";
      const signature = JSON.stringify(result);
      if (signature === previous) return;
      previous = signature;
      rememberLogScroll(panel);
      content.replaceChildren();
      if (!result.streams.length) {
        const message = task.status === "cached" ? tr("Resultado reutilizado de caché; no hay salida nueva.")
          : result.status === "running" ? tr("Los registros todavía no están disponibles.")
          : tr("No hay salida guardada para esta tarea en esta ejecución.");
        content.append(element("p", "log-empty", message));
      }
      for (const stream of result.streams) {
        const block = element("section", "log-stream");
        block.append(element("h4", "", stream.name === "stderr" ? tr("Errores") : tr("Salida estándar")));
        const output = element("pre");
        output.dataset.stream = stream.name;
        output.setAttribute("aria-label", stream.name === "stderr" ? "stderr" : "stdout");
        output.textContent = stream.text || tr("(Sin salida)");
        block.append(output);
        if (stream.truncated) block.append(element("p", "log-note", tr("Se muestran los últimos 64 KB de la selección.")));
        content.append(block);
        const position = logView?.key === key ? logView.positions.get(stream.name) : null;
        if (position) {
          output.scrollTop = position.bottom ? output.scrollHeight : position.top;
          output.scrollLeft = position.left;
        }
      }
    } catch (error) {
      if (panel.isConnected && request === logRequest) feedback.textContent = error.message;
    } finally {
      pending = false;
    }
  }
  refreshVisibleLogs = task.status === "running" ? () => fetchLogs(true) : null;
  fetchLogs();
}

function renderHistoryPage() {
  byId("history-prev").disabled = historyPage.offset === 0;
  byId("history-next").disabled = !historyPage.has_more;
  byId("history-page").textContent = tr("Página") + " " + (Math.floor(historyPage.offset / historyPage.size) + 1);
}

function renderHistory(run) {
  renderHistoryPage();
  syncResume(run);
  const selection = run?.selection;
  const summary = byId("selection-summary");
  summary.hidden = !selection;
  if (selection) {
    const source = selection.base ? tr("Referencia Git") + " · " + selection.base : selection.git ? "Git" : tr("Rutas");
    summary.textContent = `${tr("Selección por cambios")} · ${source} · ${selection.paths.join(", ")} · ${tr("Tareas")} ${selection.tasks.join(", ")}`;
  }
  byId("verify-button").disabled = !run || run.status === "running";
  byId("repro-button").hidden = !canAnalyze;
  byId("repro-button").disabled = !canAnalyze || !run || run.status === "running";
  const report = byId("report-html");
  report.hidden = !run || run.status === "running";
  if (!report.hidden) report.href = "/api/report.html?" + new URLSearchParams({run: run.id, language: locale}).toString();
  const body = byId("history");
  body.replaceChildren();
  byId("run-count").textContent = runs.length + (runs.length === 1 ? tr(" registro") : tr(" registros"));
  if (!runs.length) {
    const row = element("tr");
    const cell = element("td", "empty", byId("history-pinned").checked ? tr("Sin ejecuciones fijadas. Usa runledger pin para fijar una.") : byId("history-status").value ? tr("Sin resultados para este estado.") :
      tr("Todavía no hay ejecuciones. Ejecuta un flujo con Runledger y actualiza el historial."));
    cell.colSpan = 5;
    row.append(cell);
    body.append(row);
  }
  for (const item of runs) {
    const row = element("tr", item.id === run?.id ? "selected" : "");
    row.dataset.runId = item.id;
    const id = element("td");
    const button = element("button", "run-link", item.id.slice(0, 8));
    button.type = "button";
    button.setAttribute("aria-label", tr("Ver ejecución ") + item.id.slice(0, 8));
    button.setAttribute("aria-current", item.id === run?.id ? "true" : "false");
    button.addEventListener("click", () => {
      selectRun(item.id);
      const replacement = Array.from(byId("history").querySelectorAll("button")).find((entry) => entry.textContent === item.id.slice(0, 8));
      replacement?.focus({preventScroll: true});
    });
    id.append(button);
    if (item.pin) {
      const pin = element("span", "pin-tag", tr("Fijada"));
      if (item.pin.note) pin.title = item.pin.note;
      id.append(pin);
      if (item.pin.note) id.append(element("span", "pin-note", item.pin.note));
    }
    const state = element("td");
    state.append(badge(item.status));
    row.append(id, element("td", "", dateLabel(item.started_at)), state,
      element("td", "", item.tasks.length), element("td", "", duration(runDuration(item))));
    body.append(row);
  }
}

function resetVerification() {
  verifyRequest++;
  byId("verify-result").replaceChildren();
}

async function requestVerification(reproducibility = false) {
  const run = currentRun();
  if (!run || run.status === "running" || (reproducibility && !canAnalyze)) return;
  const request = ++verifyRequest;
  const target = byId("verify-result");
  target.replaceChildren(element("p", "log-note", tr(reproducibility ? "Comprobando reproducibilidad…" : "Comprobando entradas y salidas…")));
  byId("verify-button").disabled = true;
  byId("repro-button").disabled = true;
  try {
    const query = {run: run.id};
    if (reproducibility) query.workflow = "1";
    const response = await fetch("/api/verify?" + new URLSearchParams(query).toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("No se pudo verificar la ejecución."));
    if (request !== verifyRequest) return;
    const statuses = {verified: tr("Archivos verificados"), changed: tr("Hay archivos que ya no coinciden"),
      incomplete: tr("La ejecución está incompleta"), no_outputs: tr("Sin salidas registradas"),
      unverifiable: tr("Faltan datos para verificar")};
    if (reproducibility) {
      statuses.verified = tr("Reproducibilidad comprobada");
      statuses.changed = tr("Hay cambios en la ejecución");
    }
    target.replaceChildren(element("p", "compare-summary", tr(statuses[result.status] || result.status)),
      element("p", "log-note", tr("Ejecución ") + run.id.slice(0, 8)));
    if (result.reproducibility) {
      const check = result.reproducibility;
      const reasons = {plan_changed: "Plan modificado", workflow_changed: "Archivo del flujo modificado",
        missing_workflow: "Archivo del flujo sin registrar", dependency_changed: "Dependencia modificada",
        dependency_unverifiable: "Dependencia sin verificar",
        unavailable_executable: "Ejecutable no disponible",
        working_directory_unavailable: "Directorio de trabajo no disponible",
        required_input_globs_missing: "Patrones sin archivos",
        fingerprint_changed: "Huella modificada", missing_plan: "Datos insuficientes",
        missing_environment: "Entorno ausente",
        missing_recorded_result: "Datos insuficientes", snapshot_unavailable: "Datos insuficientes", incomplete_run: "Datos insuficientes"};
      target.append(element("h3", "", tr("Reproducibilidad")));
      if (check.reason) target.append(element("p", "log-note", tr(reasons[check.reason] || check.reason)));
      const list = element("div", "repro-grid");
      for (const task of check.tasks) {
        const status = {match: "Coincide", changed: "Cambió", unverifiable: "Datos insuficientes"}[task.status] || task.status;
        const detail = (task.reason === "required_input_globs_missing" ? tr(reasons[task.reason]) : "") ||
          task.fields?.map((field) => tr(fieldLabels[field] || field)).join(", ") ||
          (task.reason ? tr(reasons[task.reason] || task.reason) : "");
        const card = element("div", "repro-card");
        card.append(element("strong", "", task.name), element("span", "repro-state " + task.status, tr(status)));
        if (detail) card.append(element("small", "log-note", detail));
        if (task.files?.length) {
          for (const file of task.files) card.append(element("small", "log-note", file.path + " · " + tr(file.code === "input_missing" ? "Archivo ausente" : "No es un archivo")));
        } else if (task.paths?.length) card.append(element("small", "log-note", tr("Entradas") + " · " + task.paths.join(", ")));
        if (task.patterns?.length) card.append(element("small", "log-note", tr("Patrones sin archivos") + " · " + task.patterns.join(", ")));
        if (task.directory_status) card.append(element("small", "log-note", tr(task.directory_status === "missing" ? "Directorio de trabajo ausente" : "Directorio de trabajo no válido") + (task.directory ? " · " + task.directory : "")));
        if (task.reason === "unavailable_executable" && task.executable) card.append(element("small", "log-note", task.executable));
        if (task.executable_unavailable && task.reason !== "unavailable_executable") card.append(element("small", "log-note", tr("Ejecutable no disponible") + (task.executable ? " · " + task.executable : "")));
        if (task.variables?.length) card.append(element("small", "log-note", tr("Variables") + " · " + task.variables.join(", ")));
        if (task.dependencies?.length) card.append(element("small", "log-note", tr("Dependencias") + " · " + task.dependencies.join(", ")));
        list.append(card);
      }
      if (check.tasks.length) target.append(list);
    }
    const fileTarget = reproducibility ? element("details", "repro-files") : target;
    if (reproducibility) {
      fileTarget.append(element("summary", "", tr("Detalles de archivos")));
      target.append(fileTarget);
    }
    const fileStatuses = {match: tr("Coincide"), changed: tr("Cambió"), missing: tr("Ausente"), added: tr("Añadida"), unreadable: tr("No se pudo leer")};
    for (const [label, files] of [[tr("Entradas"), result.inputs], [tr("Salidas"), result.files]]) {
      if (!files.length) continue;
      fileTarget.append(element("h3", "", tr(label)));
      const list = element("ul", "impact-list");
      for (const file of files) {
        list.append(element("li", "", `${file.task} · ${file.path} · ${tr(fileStatuses[file.status] || file.status)}`));
      }
      fileTarget.append(list);
    }
    if (result.unavailable_inputs.length) {
      target.append(element("p", "log-note", tr("Sin datos de entradas · ") + result.unavailable_inputs.join(", ")));
    }
    if (result.record_issues?.length) {
      target.append(element("p", "log-note", tr("El registro contiene datos incoherentes.") + " " +
        result.record_issues.map((issue) => issue.task ? issue.task + " · " + issue.code : issue.code).join(", ")));
    }
  } catch (error) {
    if (request === verifyRequest) target.replaceChildren(element("p", "log-note", error.message));
  } finally {
    if (request === verifyRequest) {
      byId("verify-button").disabled = false;
      byId("repro-button").disabled = !canAnalyze;
    }
  }
}

function updateCompareButton() {
  const before = byId("compare-before").value;
  const after = byId("compare-after").value;
  byId("compare-button").disabled = !before || !after || before === after;
}

function resetComparison() {
  comparisonRequest++;
  byId("compare-result").replaceChildren();
  resetTaskBudget();
  updateCompareButton();
}

function resetTaskBudget() {
  taskBudgetRequest++;
  byId("task-budget-form").hidden = true;
  byId("task-budget-result").replaceChildren();
  byId("task-budget-button").disabled = false;
}

function renderTaskBudget(result) {
  const target = byId("task-budget-result");
  const labels = {within_budget: "Dentro del presupuesto", regressed: "Presupuesto superado", unavailable: "Presupuesto no disponible"};
  target.replaceChildren(element("p", "compare-summary", tr(labels[result.status] || result.status)));
  const reasons = {different_workflows: "Flujos distintos", missing_workflow_identity: "Flujo sin identificar",
    incomplete_measurements: "Mediciones incompletas", different_tasks: "Tareas distintas",
    different_dependencies: "Dependencias distintas", different_execution_conditions: "Opciones distintas",
    missing_execution_conditions: "Opciones sin registrar", different_task_outcomes: "Estados distintos"};
  if (result.reason) target.append(element("p", "log-note", tr(reasons[result.reason] || result.reason)));
  for (const task of result.tasks) {
    const delta = task.delta_seconds;
    target.append(element("p", task.regressed ? "compare-summary task-budget-regressed" : "log-note",
      task.name + " · " + (delta > 0 ? "+" : delta < 0 ? "−" : "") + duration(Math.abs(delta))
      + (task.regressed ? " · " + tr("Presupuesto superado") : "")));
  }
}

async function requestTaskBudget() {
  const before = byId("compare-before").value, after = byId("compare-after").value;
  const limit = Number(byId("task-budget-limit").value);
  if (!before || !after || before === after || !byId("task-budget-limit").value || !Number.isFinite(limit) || limit < 0 || limit > 999999) return;
  const request = ++taskBudgetRequest;
  const target = byId("task-budget-result");
  const button = byId("task-budget-button");
  button.disabled = true;
  target.replaceChildren(element("p", "log-empty", tr("Comprobando presupuesto…")));
  try {
    const response = await fetch("/api/task-budget?" + new URLSearchParams({before, after, limit: limit.toFixed(6)}).toString());
    const result = await response.json();
    if (!response.ok) throw new Error(tr("No se pudo comparar el presupuesto"));
    if (request === taskBudgetRequest) renderTaskBudget(result);
  } catch (error) {
    if (request === taskBudgetRequest) target.replaceChildren(element("p", "log-empty", error.message));
  } finally {
    if (request === taskBudgetRequest) button.disabled = false;
  }
}

function renderCompareChoices(preserveResult = false) {
  const before = byId("compare-before"), after = byId("compare-after");
  const previousBefore = before.value, previousAfter = after.value;
  const choices = new Map(runs.map((run) => [run.id, run]));
  for (const id of [previousBefore, previousAfter]) {
    if (!choices.has(id) && compareChoices.has(id)) choices.set(id, compareChoices.get(id));
  }
  compareChoices = choices;
  const available = Array.from(choices.values());
  for (const select of [before, after]) {
    select.replaceChildren();
    select.disabled = available.length < 2;
    for (const run of available) {
      const option = element("option", "", run.id.slice(0, 8) + " · " + dateLabel(run.started_at));
      option.value = run.id;
      select.append(option);
    }
  }
  if (available.length) {
    before.value = choices.has(previousBefore) ? previousBefore : (available[1] || available[0]).id;
    after.value = choices.has(previousAfter) ? previousAfter : available[0].id;
    if (before.value === after.value && available.length >= 2) {
      if (!choices.has(previousAfter)) after.value = available.find((run) => run.id !== before.value).id;
      else if (!choices.has(previousBefore)) before.value = available.find((run) => run.id !== after.value).id;
    }
  }
  if (!preserveResult || previousBefore !== before.value || previousAfter !== after.value) resetComparison();
  if (available.length < 2) {
    byId("compare-result").replaceChildren();
    byId("compare-result").append(element("p", "log-empty", tr("Se necesitan al menos dos ejecuciones.")));
  }
}

function renderComparison(result) {
  byId("task-budget-form").hidden = false;
  const target = byId("compare-result");
  target.replaceChildren();
  const changed = result.tasks.filter((task) => task.change === "changed").length;
  const added = result.tasks.filter((task) => task.change === "added").length;
  const removed = result.tasks.filter((task) => task.change === "removed").length;
  target.append(element("p", "compare-summary",
    changed + tr(" tareas cambiaron · ") + added + tr(" añadidas · ") + removed + tr(" eliminadas")));
  if (!result.workflow.available) {
    target.append(element("p", "log-note", tr("No hay datos suficientes para comparar el archivo del flujo.")));
  } else if (result.workflow.changed) {
    target.append(element("p", "log-note", tr("El archivo del flujo cambió.")));
  }
  if (result.run_fields.length) {
    target.append(element("p", "log-note", tr("Datos de ejecución que cambiaron ") +
      result.run_fields.map((field) => tr(fieldLabels[field] || field)).join(", ")));
  }
  const timing = result.timing;
  const timings = new Map((timing?.tasks || []).map((task) => [task.name, task]));
  const deltaLabel = (seconds) => seconds === null || seconds === undefined ? "—"
    : (seconds > 0 ? "+" : seconds < 0 ? "−" : "") + duration(Math.abs(seconds));
  if (timing) {
    const summary = element("div", "timing-deltas");
    for (const [label, delta] of [["Cambio de tiempo total", timing.wall_delta_seconds],
      ["Cambio de ruta crítica", timing.critical_path_delta_seconds]]) {
      if (delta !== null) summary.append(element("span", "", tr(label) + " · " + deltaLabel(delta)));
    }
    if (summary.childNodes.length) target.append(summary);
  }
  const wrap = element("div", "table-wrap");
  const table = element("table", "compare-table");
  const head = element("thead"), headings = element("tr");
  for (const title of [tr("Tarea"), tr("Cambio"), tr("Anterior"), tr("Posterior"), tr("Detalle")]) {
    headings.append(element("th", "", tr(title)));
  }
  head.append(headings);
  const body = element("tbody");
  for (const task of result.tasks) {
    const row = element("tr");
    const before = element("td"), after = element("td"), detail = element("td");
    before.append(task.before_status ? badge(task.before_status) : document.createTextNode("—"));
    after.append(task.after_status ? badge(task.after_status) : document.createTextNode("—"));
    if (task.fields.length) {
      detail.append(element("div", "", task.fields.map((field) => tr(fieldLabels[field] || field)).join(", ")));
    }
    if (task.outcomes) {
      const describe = (value) => Array.isArray(value) ? value.map((item) =>
        typeof item === "object" && item !== null ? item.number + " " + item.status + " (" + (item.returncode ?? "—") + ")" : String(item)
      ).join(", ") || "—" : value == null ? "—" : String(value);
      for (const field of Object.keys(task.outcomes.before)) {
        detail.append(element("div", "compare-paths", tr(fieldLabels[field] || field) + " · "
          + describe(task.outcomes.before[field]) + " → " + describe(task.outcomes.after[field])));
      }
    }
    for (const [field, paths] of Object.entries(task.paths)) {
      detail.append(element("div", "compare-paths", (tr(fieldLabels[field] || field)) + " · " + paths.join(", ")));
    }
    if (task.provenance_unavailable) {
      detail.append(element("div", "compare-paths", tr("Procedencia incompleta")));
    }
    const delta = timings.get(task.name)?.delta_seconds;
    if (delta !== null && delta !== undefined) {
      detail.append(element("div", "compare-paths", tr("Cambio de duración") + " · " + deltaLabel(delta)));
    }
    row.append(element("td", "compare-task", task.name),
      element("td", "", tr(changeLabels[task.change] || task.change)), before, after, detail);
    body.append(row);
  }
  table.append(head, body);
  wrap.append(table);
  target.append(wrap);
  const download = element("a", "comparison-download", tr("Descargar comparación en Markdown"));
  download.href = "/api/diff.md?" + new URLSearchParams({before: result.before, after: result.after, language: locale}).toString();
  download.download = "runledger-comparison.md";
  target.append(download);
}

const doctorLabels = {
  environment_missing: "Variable de entorno ausente", executable_missing: "Ejecutable ausente",
  executable_unavailable: "Ejecutable no disponible", input_glob_unavailable: "Patrón de entrada no disponible",
  input_glob_empty: "Patrón sin archivos",
  input_not_file: "Entrada no es un archivo", input_missing: "Entrada ausente",
  output_not_file: "Salida no es un archivo", output_parent_not_directory: "Directorio de salida no válido",
  working_directory_missing: "Directorio de trabajo ausente", working_directory_not_directory: "Directorio de trabajo no válido",
};

function renderDoctor(result) {
  const target = byId("doctor-result");
  const heading = result.status !== "ready" ? "Requisitos pendientes" : result.warnings?.length
    ? "Flujo preparado con advertencias" : "Flujo preparado";
  target.replaceChildren(element("p", "log-note", tr(heading)
    + " · " + result.task_count + " " + tr("Tareas")));
  for (const [items, style] of [[result.issues, "doctor-issue"], [result.warnings || [], "doctor-warning"]]) {
    for (const issue of items) {
      const row = element("div", style);
      const detail = issue.path || issue.variable;
      row.append(element("p", "timeline-task", issue.task + " · " + tr(doctorLabels[issue.code] || issue.code)
        + (detail ? " · " + detail : "")));
      row.append(element("p", "log-note", issue.hints[locale]));
      target.append(row);
    }
  }
}

async function requestDoctor() {
  if (!canAnalyze) return;
  const request = ++doctorRequest, target = byId("doctor-result"), button = byId("doctor-button");
  doctorLoading = true;
  lastDoctor = null;
  button.disabled = true;
  target.replaceChildren(element("p", "log-note", tr("Comprobando requisitos…")));
  try {
    const response = await fetch("/api/doctor");
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== doctorRequest || !canAnalyze) return;
    lastDoctor = result;
    renderDoctor(result);
  } catch (_) {
    if (request === doctorRequest) target.replaceChildren(element("p", "log-note", tr("No se pudo comprobar el flujo.")));
  } finally {
    if (request === doctorRequest) { doctorLoading = false; button.disabled = !canAnalyze; }
  }
}

function render() {
  const run = currentRun();
  renderMetrics(run);
  renderGraph(run);
  syncTimeline(run);
  syncDiagnosis(run);
  syncEstimate(run);
  if (lastDoctor) renderDoctor(lastDoctor);
  renderDetail(run);
  renderHistory(run);
}

async function requestImpact(mode = "paths") {
  const target = byId("impact-result");
  if (planImpact) resetPlan();
  impactSelection = null;
  syncAffectedButton();
  const paths = byId("impact-paths").value.split(/\r?\n/).filter((path) => path.length > 0);
  const base = byId("impact-base").value.trim();
  if (mode === "base" && !base) {
    target.replaceChildren(element("p", "log-empty", tr("Indica una referencia Git.")));
    return;
  }
  if (mode === "paths" && !paths.length) {
    target.replaceChildren(element("p", "log-empty", tr("Indica al menos una ruta.")));
    return;
  }
  const query = new URLSearchParams();
  if (mode === "git") query.set("git", "1");
  else if (mode === "base") query.set("base", base);
  else for (const path of paths) query.append("path", path);
  const request = ++impactRequest;
  target.replaceChildren(element("p", "log-empty", tr("Consultando impacto…")));
  try {
    const response = await fetch("/api/impact?" + query.toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("No se pudo consultar el impacto."));
    if (request !== impactRequest) return;
    if (result.tasks.length && result.selection_sha256) {
      impactSelection = {spec: mode === "git" ? {git: true} : mode === "base" ? {base} : {paths}, sha: result.selection_sha256};
      syncAffectedButton();
    }
    target.replaceChildren(element("p", "compare-summary", result.tasks.length + tr(" tareas potencialmente afectadas")));
    if (result.workflow_changed) {
      target.append(element("p", "log-note", tr("El archivo del flujo cambió. Se incluyen todas las tareas seleccionadas.")));
    }
    const list = element("ul", "impact-list");
    for (const task of result.tasks) {
      const reasons = [
        ...task.inputs.map((path) => tr("entrada ") + path),
        ...task.outputs.map((path) => tr("salida ") + path),
        ...task.dependencies.map((name) => tr("depende de ") + name)
      ];
      if (result.workflow_changed) reasons.push(tr("flujo modificado"));
      list.append(element("li", "", task.name + " · " + reasons.join(", ")));
    }
    if (result.tasks.length) target.append(list);
    if (result.unmatched.length) {
      target.append(element("p", "log-note", tr("Sin declaración en el flujo · ") + result.unmatched.join(", ")));
    }
  } catch (error) {
    if (request === impactRequest) target.replaceChildren(element("p", "log-empty", error.message));
  }
}

function notice(message) {
  byId("notice").textContent = message;
}

function updateRunButton() {
  const target = byId("run-target").value;
  const unavailable = runningDemo || !targetsReady || !validJobs() || Boolean(target && !targetNames.has(target));
  byId("run-button").disabled = !canRun || unavailable;
  byId("plan-button").disabled = !canAnalyze || unavailable || planLoading;
  syncResume(currentRun());
  syncAffectedButton();
}

function syncAffectedButton() {
  const button = byId("run-affected");
  button.hidden = !canRun || !impactSelection;
  button.disabled = !canRun || !impactSelection || runningDemo || !validJobs();
  const preview = byId("preview-affected");
  preview.hidden = !canAnalyze || !impactSelection;
  preview.disabled = !canAnalyze || !impactSelection || runningDemo || !validJobs() || planLoading;
}

function validJobs() {
  const jobs = Number(byId("run-jobs").value);
  return Number.isInteger(jobs) && jobs >= 1 && jobs <= 16;
}

function syncResume(run) {
  const button = byId("resume-button");
  button.hidden = !canRun;
  button.disabled = !canRun || !targetsReady || !validJobs() || runningDemo || !run || !["failed", "interrupted"].includes(run.status);
  const preview = byId("resume-preview");
  preview.hidden = !canAnalyze;
  preview.disabled = !canAnalyze || !targetsReady || !validJobs() || runningDemo || !run || !["failed", "interrupted"].includes(run.status);
}

const planStatuses = {execute: "Se ejecutará", cached: "En caché", resumed: "Reanudada", deferred: "Pendiente de dependencias", blocked: "Bloqueada"};
const planReasons = {
  unmatched_input_globs: "Patrones sin archivos",
  hit: "Resultado reutilizado", resumed: "Reanudada", forced: "Caché ignorada", disabled: "Caché desactivada", missing_entry: "Sin resultado previo",
  dependency_blocked: "Dependencia bloqueada", dependency_pending: "Dependencia pendiente", dependency_will_run: "La dependencia se ejecutará",
  working_directory_missing: "Directorio de trabajo ausente", working_directory_not_directory: "El directorio de trabajo no es un directorio",
  unavailable_executable: "Ejecutable no disponible", missing_environment: "Entorno ausente", unavailable_input: "Entrada no disponible",
  invalid_entry: "Entrada de caché no válida", unreadable_entry: "Entrada de caché no legible", missing_outputs: "Salidas ausentes",
  changed_outputs: "Salidas modificadas", unreadable_outputs: "Salidas no legibles"
};

function renderPlan(result) {
  const target = byId("plan-result");
  target.replaceChildren();
  if (result.schedule) {
    target.append(element("h3", "", tr("Rondas posibles")));
    target.append(element("p", "log-note", tr("Las rondas respetan dependencias y recursos. No consideran la caché ni las duraciones reales.")));
    const rounds = element("div", "plan-rounds");
    result.schedule.waves.forEach((wave, index) => {
      const card = element("div", "plan-round");
      card.append(element("strong", "plan-round-title", `${tr("Ronda")} ${index + 1}`));
      const names = element("div", "plan-chips");
      for (const task of wave.tasks) names.append(element("span", "plan-chip", task));
      card.append(names);
      if (wave.resources.length) card.append(element("small", "log-note", `${tr("Recursos")} · ${wave.resources.join(", ")}`));
      rounds.append(card);
    });
    target.append(rounds, element("h3", "plan-decisions-title", tr("Decisiones por tarea")));
  }
  const explanations = new Map((result.explanation?.tasks || []).map((task) => [task.name, task]));
  for (const task of result.tasks) {
    const row = element("div", "plan-row");
    row.append(element("strong", "", task.name));
    row.append(element("span", "badge plan-status " + task.status, tr(planStatuses[task.status] || task.status)));
    if (task.reason) row.append(element("small", "log-note", tr(planReasons[task.reason] || task.reason)));
    if (task.patterns?.length) row.append(element("small", "log-note", task.patterns.join(", ")));
    row.append(element("small", "log-note", task.dependencies.length
      ? tr("Depende de") + " · " + task.dependencies.join(", ") : tr("Sin dependencias")));
    const explanation = explanations.get(task.name);
    if (explanation) {
      const labels = {same: "Sin cambios de huella", different: "Huella diferente", unavailable: "Comparación no disponible",
        no_baseline_task: "Tarea sin referencia"};
      const details = element("div", "plan-explanation");
      details.append(element("strong", "", tr(labels[explanation.comparison] || "Comparación no disponible")));
      if (explanation.fields.length) details.append(element("small", "log-note", tr("Campos modificados") + " · "
        + explanation.fields.map((field) => tr(fieldLabels[field] || field)).join(", ")));
      for (const [field, paths] of Object.entries(explanation.paths)) {
        details.append(element("small", "log-note", tr(fieldLabels[field] || field) + " · " + paths.join(", ")));
      }
      row.append(details);
    }
    target.append(row);
  }
}

function resetPlan() {
  planRequest++;
  planLoading = false;
  lastPlan = null;
  lastPlanQuery = null;
  byId("plan-explain-form").hidden = true;
  byId("plan-explain-status").textContent = "";
  planResume = false;
  planImpact = false;
  byId("plan-panel").hidden = true;
  byId("plan-title").textContent = tr("Plan de ejecución");
  updateRunButton();
}

async function requestPlan(resume = null, impact = null) {
  const request = ++planRequest;
  lastPlanQuery = null;
  byId("plan-explain-form").hidden = true;
  byId("plan-explain-status").textContent = "";
  planResume = Boolean(resume);
  planImpact = Boolean(impact);
  lastPlan = null;
  const target = byId("run-target").value;
  const query = new URLSearchParams({fresh: !resume && byId("fresh").checked ? "1" : "0", jobs: String(Number(byId("run-jobs").value))});
  if (resume) query.set("resume", resume);
  else if (impact) {
    query.set("impact_sha256", impact.sha);
    if (impact.spec.git) query.set("git", "1");
    else if (impact.spec.base) query.set("base", impact.spec.base);
    else for (const path of impact.spec.paths) query.append("path", path);
  }
  else if (target) query.set("target", target);
  planLoading = true;
  updateRunButton();
  byId("plan-panel").hidden = false;
  byId("plan-title").textContent = tr(resume ? "Plan de reanudación" : impact ? "Plan de tareas afectadas" : "Plan de ejecución");
  if (resume || impact) byId("plan-panel").scrollIntoView?.({behavior: "smooth", block: "start"});
  byId("plan-result").replaceChildren(element("p", "log-note", tr("Consultando plan…")));
  try {
    const response = await fetch("/api/plan?" + query);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("No se pudo consultar el plan."));
    if (request === planRequest) {
      lastPlan = result; lastPlanQuery = query.toString(); renderPlan(result); syncPlanBaselines();
    }
  } catch (error) {
    if (request === planRequest) byId("plan-result").replaceChildren(element("p", "log-note", error.message));
  } finally {
    if (request === planRequest) { planLoading = false; syncPlanBaselines(); updateRunButton(); }
  }
}

function syncPlanBaselines() {
  const form = byId("plan-explain-form"), select = byId("plan-baseline");
  if (!lastPlanQuery) { form.hidden = true; return; }
  const previous = select.value;
  const choices = new Map(runs.filter((run) => run.status !== "running").map((run) => [run.id, run]));
  if (previous && !choices.has(previous) && planBaselineChoices.has(previous)) choices.set(previous, planBaselineChoices.get(previous));
  planBaselineChoices = choices;
  const options = Array.from(choices.values(), (run) => {
    const option = element("option", "", run.id.slice(0, 8) + " · " + dateLabel(run.started_at));
    option.value = run.id;
    return option;
  });
  select.replaceChildren(...options);
  select.value = choices.has(previous) ? previous : choices.has(selectedRun) ? selectedRun : options[0]?.value || "";
  form.hidden = !options.length;
  byId("plan-explain-button").disabled = !select.value || planLoading;
}

async function requestPlanExplanation() {
  const baseline = byId("plan-baseline").value;
  if (!canAnalyze || !lastPlanQuery || !baseline || planLoading) return;
  const request = ++planRequest, query = new URLSearchParams(lastPlanQuery);
  query.set("against", baseline);
  planLoading = true;
  byId("plan-explain-button").disabled = true;
  byId("plan-explain-status").textContent = tr("Comparando con la referencia…");
  try {
    const response = await fetch("/api/plan?" + query);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("No se pudo explicar el plan."));
    if (request !== planRequest) return;
    lastPlan = result;
    renderPlan(result);
    byId("plan-explain-status").textContent = "";
  } catch (error) {
    if (request === planRequest) byId("plan-explain-status").textContent = error.message;
  } finally {
    if (request === planRequest) { planLoading = false; byId("plan-explain-button").disabled = !byId("plan-baseline").value; updateRunButton(); }
  }
}

async function loadTargets() {
  resetPlan();
  const request = ++targetRequest;
  targetsReady = false;
  byId("run-target").disabled = true;
  updateRunButton();
  try {
    const response = await fetch("/api/targets");
    const result = await response.json();
    if (!response.ok || !Array.isArray(result.targets)) throw new Error(result.error || tr("No se pudieron cargar las tareas del flujo."));
    if (request !== targetRequest) return;
    const select = byId("run-target"), previous = select.value;
    targetNames = new Set(result.targets);
    const all = document.createElement("option");
    all.value = "";
    all.dataset.i18n = "Todas las tareas";
    all.textContent = tr("Todas las tareas");
    const options = [all, ...result.targets.map((name) => {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      return option;
    })];
    if (previous && !targetNames.has(previous)) {
      const missing = document.createElement("option");
      missing.value = previous;
      missing.textContent = previous + " · " + tr("Tarea no disponible");
      missing.disabled = true;
      options.push(missing);
    }
    select.replaceChildren(...options);
    select.value = previous;
    select.disabled = runningDemo;
    targetsReady = true;
    updateRunButton();
  } catch (error) {
    if (request === targetRequest) notice(error.message);
  }
}

byId("run-target").addEventListener("change", resetPlan);
byId("fresh").addEventListener("change", resetPlan);
byId("run-jobs").addEventListener("input", resetPlan);
byId("plan-button").addEventListener("click", () => requestPlan());
byId("plan-explain-form").addEventListener("submit", (event) => { event.preventDefault(); requestPlanExplanation(); });
byId("plan-baseline").addEventListener("change", () => {
  planRequest++;
  planLoading = false;
  byId("plan-explain-status").textContent = "";
  if (lastPlan?.explanation) { delete lastPlan.explanation; renderPlan(lastPlan); }
  byId("plan-explain-button").disabled = !byId("plan-baseline").value;
  updateRunButton();
});
byId("resume-preview").addEventListener("click", () => {
  const run = currentRun();
  if (run && ["failed", "interrupted"].includes(run.status)) return requestPlan(run.id);
});

async function load(preferred = null, automatic = false) {
  const request = ++stateRequest;
  const query = new URLSearchParams();
  if (byId("history-status").value) query.set("status", byId("history-status").value);
  if (byId("history-pinned").checked) query.set("pinned", "1");
  if (historyOffset) query.set("offset", String(historyOffset));
  const response = await fetch("/api/state" + (query.toString() ? "?" + query : ""));
  if (!response.ok) throw new Error(tr("No se pudo cargar el historial."));
  const state = await response.json();
  if (request !== stateRequest || (automatic && !byId("auto-refresh").checked && !runningDemo)) return;
  if (state.pin_error && byId("history-pinned").checked) {
    byId("history-pinned").checked = false;
    historyOffset = 0;
    return load(preferred, automatic);
  }
  if (historyOffset && !state.runs.length) {
    historyOffset = 0;
    return load(preferred, automatic);
  }
  historyPage = state.history_page || {offset: historyOffset, size: 30, has_more: false};
  byId("pin-warning").hidden = !state.pin_error;
  byId("history-pinned").disabled = Boolean(state.pin_error);
  renderHistoryPage();
  const oldRuns = runs;
  const oldSelected = currentRun();
  if (automatic && JSON.stringify(oldRuns) === JSON.stringify(state.runs)) {
    renderMetrics(currentRun());
    for (const row of byId("history").querySelectorAll("tr[data-run-id]")) {
      const run = runs.find((item) => item.id === row.dataset.runId);
      if (run?.status === "running") row.lastElementChild.textContent = duration(runDuration(run));
    }
    return;
  }
  if (!stateLoaded) byId("run-jobs").value = String(state.default_jobs || 1);
  stateLoaded = true;
  runs = state.runs;
  if (lastPlanQuery) syncPlanBaselines();
  token = state.token || "";
  isDemo = state.is_demo ?? (state.can_run !== false);
  canRun = Boolean(state.can_run);
  canAnalyze = Boolean(state.can_analyze);
  byId("doctor-panel").hidden = !canAnalyze;
  byId("doctor-button").disabled = !canAnalyze || doctorLoading;
  byId("impact-panel").hidden = !state.can_analyze;
  byId("estimate-panel").hidden = !state.can_analyze;
  byId("impact-git").hidden = isDemo;
  byId("impact-base-group").hidden = isDemo;
  if (isDemo && !byId("impact-paths").value) byId("impact-paths").value = "measurements.csv";
  byId("run-actions").hidden = !canAnalyze && !canRun;
  byId("run-button").hidden = !canRun;
  updateRunButton();
  byId("project-context").dataset.project = state.project || "";
  byId("project-context").textContent = isDemo ? tr("PROYECTO DE DEMOSTRACIÓN") : tr("PROYECTO LOCAL · ") + state.project;
  byId("project-subtitle").textContent = isDemo
    ? tr("Explora el flujo de tareas y el historial de resultados.")
    : canRun ? tr("Consulta y ejecuta el flujo configurado de tu proyecto.") : tr("Consulta las ejecuciones y dependencias de tu proyecto en modo de solo lectura.");
  byId("footer").textContent = isDemo ? tr("Runledger · Datos de demostración locales") : canRun ? tr("Runledger · Proyecto local") : tr("Runledger · Proyecto local de solo lectura");
  const wanted = preferred || selectedRun;
  selectedRun = runs.some((run) => run.id === wanted) ? wanted : runs[0]?.id;
  const selectedChanged = JSON.stringify(oldSelected) !== JSON.stringify(currentRun());
  if (!automatic || selectedChanged) resetVerification();
  const ids = (items) => items.map((run) => run.id).join(",");
  if (!automatic || ids(oldRuns) !== ids(runs)) renderCompareChoices(automatic);
  if (automatic && oldRuns.some((run) =>
    [byId("compare-before").value, byId("compare-after").value].includes(run.id) &&
    JSON.stringify(run) !== JSON.stringify(runs.find((item) => item.id === run.id)))) resetComparison();
  if (!automatic) {
    render();
  } else {
    const active = document.activeElement;
    const focusedRun = byId("history").contains(active) ? active.textContent : null;
    const focusedTask = byId("stages").contains(active) ? active.dataset.name : null;
    if (selectedChanged) {
      const run = currentRun();
      renderMetrics(run);
      renderGraph(run);
      syncTimeline(run);
      syncDiagnosis(run);
      syncEstimate(run);
      renderDetail(run);
    }
    renderHistory(currentRun());
    if (focusedRun) Array.from(byId("history").querySelectorAll("button")).find((item) => item.textContent === focusedRun)?.focus({preventScroll: true});
    if (focusedTask) Array.from(byId("stages").querySelectorAll(".node")).find((item) => item.dataset.name === focusedTask)?.focus({preventScroll: true});
  }
}

function scheduleAutoRefresh() {
  clearTimeout(autoTimer);
  const enabled = byId("auto-refresh").checked;
  byId("auto-status").textContent = enabled ? tr("El historial se actualiza cada 3 segundos mientras esta pestaña está visible.") : "";
  if (!enabled || document.hidden) return;
  autoTimer = setTimeout(async () => {
    try {
      await load(null, true);
      await refreshVisibleLogs?.();
    } catch (error) {
      if (byId("auto-refresh").checked) byId("auto-status").textContent = tr("No se pudo actualizar. Se volverá a intentar.");
      autoTimer = setTimeout(scheduleAutoRefresh, 3000);
      return;
    }
    scheduleAutoRefresh();
  }, 3000);
}

byId("auto-refresh").addEventListener("change", scheduleAutoRefresh);
document.addEventListener("visibilitychange", scheduleAutoRefresh);

async function changeHistoryPage(offset) {
  const previous = historyOffset;
  historyOffset = offset;
  try {
    await load();
  } catch (error) {
    historyOffset = previous;
    notice(error.message);
  }
}

byId("history-status").addEventListener("change", () => changeHistoryPage(0));
byId("history-pinned").addEventListener("change", () => changeHistoryPage(0));
byId("history-prev").addEventListener("click", () => changeHistoryPage(Math.max(0, historyPage.offset - historyPage.size)));
byId("history-next").addEventListener("click", () => { if (historyPage.has_more) changeHistoryPage(historyPage.offset + historyPage.size); });

byId("verify-button").addEventListener("click", () => requestVerification());
byId("diagnose-button").addEventListener("click", requestDiagnosis);
byId("repro-button").addEventListener("click", () => requestVerification(true));
byId("timeline-button").addEventListener("click", requestTimeline);
byId("doctor-button").addEventListener("click", requestDoctor);
byId("estimate-button").addEventListener("click", () => requestEstimate());
byId("scaling-button").addEventListener("click", () => requestEstimate(true));
byId("estimate-jobs").addEventListener("change", () => { resetEstimate(); syncEstimate(currentRun()); });
byId("impact-form").addEventListener("submit", (event) => {
  event.preventDefault();
  requestImpact();
});
byId("impact-git").addEventListener("click", () => requestImpact("git"));
byId("impact-compare-base").addEventListener("click", () => requestImpact("base"));
function resetImpact() {
  if (planImpact) resetPlan();
  impactRequest++;
  impactSelection = null;
  syncAffectedButton();
  byId("impact-result").replaceChildren();
}
byId("preview-affected").addEventListener("click", () => {
  if (impactSelection) return requestPlan(null, impactSelection);
});
byId("run-affected").addEventListener("click", () => {
  if (impactSelection) return startDashboardRun(null, impactSelection);
});
byId("impact-paths").addEventListener("input", resetImpact);
byId("impact-base").addEventListener("input", resetImpact);
byId("compare-before").addEventListener("change", resetComparison);
byId("compare-after").addEventListener("change", resetComparison);
byId("task-budget-form").addEventListener("submit", (event) => { event.preventDefault(); requestTaskBudget(); });
byId("task-budget-limit").addEventListener("input", () => {
  taskBudgetRequest++;
  byId("task-budget-result").replaceChildren();
  byId("task-budget-button").disabled = false;
});
byId("compare-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const before = byId("compare-before").value, after = byId("compare-after").value;
  if (!before || !after || before === after) return;
  resetTaskBudget();
  const request = ++comparisonRequest;
  const target = byId("compare-result");
  target.replaceChildren(element("p", "log-empty", tr("Comparando ejecuciones…")));
  byId("compare-button").disabled = true;
  try {
    const response = await fetch("/api/diff?" + new URLSearchParams({before, after}).toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("No se pudieron comparar las ejecuciones."));
    if (request === comparisonRequest) renderComparison(result);
  } catch (error) {
    if (request === comparisonRequest) target.replaceChildren(element("p", "log-empty", error.message));
  } finally {
    if (request === comparisonRequest) updateCompareButton();
  }
});

async function startDashboardRun(resume = null, impact = null) {
  const button = byId("run-button");
  const target = byId("run-target").value;
  if (!canRun || !targetsReady || !validJobs() || runningDemo || (!resume && !impact && target && !targetNames.has(target))) return;
  activeRunKey = crypto.randomUUID().replace(/-/g, "");
  runningDemo = true;
  resetPlan();
  button.disabled = true;
  byId("run-target").disabled = true;
  byId("run-jobs").disabled = true;
  button.querySelector("span").textContent = tr("Ejecutando…");
  const cancel = byId("cancel-run");
  cancel.hidden = false;
  cancel.disabled = false;
  let refreshTimer;
  const refreshRunning = async () => {
    if (!runningDemo) return;
    try { await load(null, true); } catch (_) { /* A later refresh can retry. */ }
    if (runningDemo) refreshTimer = setTimeout(refreshRunning, 2000);
  };
  refreshTimer = setTimeout(refreshRunning, 1000);
  notice("");
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Runledger-Token": token, "X-Runledger-Run-Key": activeRunKey},
      body: JSON.stringify(resume ? {fresh: false, resume, jobs: Number(byId("run-jobs").value)} :
        {fresh: byId("fresh").checked, jobs: Number(byId("run-jobs").value),
          ...(impact ? {impact: impact.spec, impact_sha256: impact.sha} : target ? {targets: [target]} : {})})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("La ejecución falló."));
    if (result.status === "no_tasks") { notice(tr("Ninguna tarea afectada.")); return; }
    selectedTask = null;
    await load(result.id);
    notice(tr(result.status === "succeeded" ? "Ejecución completada y guardada en el historial."
      : result.status === "interrupted" ? "Ejecución interrumpida y guardada en el historial."
      : "Ejecución fallida y guardada en el historial."));
  } catch (error) {
    notice(error.message);
  } finally {
    runningDemo = false;
    if (impact) resetImpact();
    activeRunKey = "";
    clearTimeout(refreshTimer);
    cancel.hidden = true;
    byId("run-target").disabled = false;
    byId("run-jobs").disabled = false;
    updateRunButton();
    button.querySelector("span").textContent = tr("Ejecutar flujo");
  }
}

byId("run-button").addEventListener("click", () => startDashboardRun());
byId("resume-button").addEventListener("click", () => {
  const run = currentRun();
  if (run && ["failed", "interrupted"].includes(run.status)) return startDashboardRun(run.id);
});

byId("cancel-run").addEventListener("click", async () => {
  const button = byId("cancel-run");
  button.disabled = true;
  try {
    const response = await fetch("/api/cancel-run", {
      method: "POST", headers: {"Content-Type": "application/json", "X-Runledger-Token": token,
        "X-Runledger-Run-Key": activeRunKey}, body: "{}"
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || tr("La ejecución falló."));
    notice(tr("Cancelación solicitada."));
  } catch (error) {
    notice(error.message);
    button.disabled = false;
  }
});

byId("refresh").addEventListener("click", async () => {
  const button = byId("refresh");
  button.disabled = true;
  notice("");
  try {
    await load();
    if (canAnalyze && !runningDemo) await loadTargets();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
  }
});

byId("stats-refresh").addEventListener("click", async () => {
  const button = byId("stats-refresh"), target = byId("stats-result");
  button.disabled = true;
  target.replaceChildren(element("p", "log-empty", tr("Cargando tiempos…")));
  try {
    const response = await fetch("/api/stats");
    if (!response.ok) throw new Error();
    lastStats = await response.json();
    renderStats(lastStats);
    button.textContent = tr("Actualizar tiempos");
  } catch (_) {
    lastStats = null;
    target.replaceChildren(element("p", "log-empty", tr("No se pudieron cargar los tiempos.")));
  } finally {
    button.disabled = false;
  }
});

byId("language").addEventListener("change", (event) => {
  locale = event.target.value === "es" ? "es" : "en";
  try { localStorage.setItem("runledger-language", locale); } catch (_) {}
  applyLocale();
  if (lastStats) {
    renderStats(lastStats);
    byId("stats-refresh").textContent = tr("Actualizar tiempos");
  }
  resetVerification();
  resetComparison();
  resetImpact();
  notice("");
  renderCompareChoices(true);
  render();
  scheduleAutoRefresh();
  if (stateLoaded) {
    byId("project-context").textContent = isDemo ? tr("PROYECTO DE DEMOSTRACIÓN") : tr("PROYECTO LOCAL · ") + (byId("project-context").dataset.project || "");
    byId("project-subtitle").textContent = isDemo ? tr("Explora el flujo de tareas y el historial de resultados.") : canRun ? tr("Consulta y ejecuta el flujo configurado de tu proyecto.") : tr("Consulta las ejecuciones y dependencias de tu proyecto en modo de solo lectura.");
    byId("footer").textContent = isDemo ? tr("Runledger · Datos de demostración locales") : canRun ? tr("Runledger · Proyecto local") : tr("Runledger · Proyecto local de solo lectura");
  }
  if (lastPlan) renderPlan(lastPlan);
  if (planResume) byId("plan-title").textContent = tr("Plan de reanudación");
  if (planImpact) byId("plan-title").textContent = tr("Plan de tareas afectadas");
  byId("run-button").querySelector("span").textContent = tr(runningDemo ? "Ejecutando…" : "Ejecutar flujo");
});
applyLocale();
byId("run-button").disabled = true;
load().then(async () => { if (canAnalyze) await loadTargets(); }).catch((error) => notice(error.message));
const graphObserver = new ResizeObserver(() => requestAnimationFrame(() => { updateGraphScroll(); drawEdges(); }));
graphObserver.observe(byId("graph"));
graphObserver.observe(byId("graph-viewport"));
