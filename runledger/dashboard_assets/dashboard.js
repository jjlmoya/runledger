"use strict";

const byId = (id) => document.getElementById(id);
const labels = {
  succeeded: "Correcta", cached: "En caché", restored: "Restaurada",
  resumed: "Reanudada", failed: "Fallida", running: "En curso", interrupted: "Interrumpida", skipped: "Omitida"
};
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
let selectedRun = null;
let selectedTask = null;
let logRequest = 0;
let comparisonRequest = 0;
let impactRequest = 0;
let verifyRequest = 0;
let stateRequest = 0;
let autoTimer = null;
let refreshVisibleLogs = null;
let logView = null;

const changeLabels = {
  added: "Añadida", removed: "Eliminada", changed: "Cambió",
  unchanged: "Sin cambios", unknown: "Sin datos suficientes"
};
const fieldLabels = {
  status: "estado", fingerprint: "huella", outputs: "salidas", output_modes: "permisos de salida",
  blocked_by: "bloqueos", inputs: "entradas", input_modes: "permisos de entrada",
  dependencies: "dependencias", environment: "entorno", argv: "comando",
  executable: "ejecutable", platform: "plataforma", timeout: "tiempo límite",
  retries: "reintentos", retry_delay: "pausa entre reintentos", retry_codes: "códigos de reintento",
  fingerprint_format: "formato de huella", targets: "tareas solicitadas", jobs: "paralelismo",
  options: "opciones", selection: "selección por cambios"
};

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
  return element("span", "badge " + statusClass(status), labels[status] || status);
}

function duration(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  if (seconds < 1) return Math.round(seconds * 1000) + " ms";
  if (seconds < 60) return seconds.toFixed(2) + " s";
  return Math.floor(seconds / 60) + " min " + Math.round(seconds % 60) + " s";
}

function runDuration(run) {
  if (!run.started_at || (!run.finished_at && run.status !== "running")) return null;
  return Math.max(0, ((run.finished_at ? Date.parse(run.finished_at) : Date.now()) - Date.parse(run.started_at)) / 1000);
}

function dateLabel(value) {
  if (!value || Number.isNaN(Date.parse(value))) return "—";
  return new Intl.DateTimeFormat("es", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"
  }).format(new Date(value));
}

function currentRun() {
  return runs.find((run) => run.id === selectedRun) || runs[0];
}

function selectRun(id) {
  selectedRun = id;
  selectedTask = null;
  resetVerification();
  render();
}

function renderMetrics(run) {
  byId("metric-status").textContent = run ? labels[run.status] || run.status : "—";
  byId("metric-tasks").textContent = run ? run.tasks.length : "—";
  byId("metric-cache").textContent = run ? run.tasks.filter((task) => statusClass(task.status) === "cached").length : "—";
  byId("metric-time").textContent = run ? duration(runDuration(run)) : "—";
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
  if (!run) {
    stages.append(element("p", "empty", "Selecciona una ejecución del historial para ver el flujo."));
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
    ? "Algunas dependencias no quedaron registradas en esta ejecución."
    : "Selecciona una tarea para ver sus detalles.";
  if (!run.tasks.some((task) => task.name === selectedTask)) selectedTask = run.tasks.at(-1)?.name;
  groups.forEach((group, index) => {
    const stage = element("div", "stage");
    stage.append(element("span", "stage-label", "ETAPA " + String(index + 1).padStart(2, "0")));
    for (const task of group) {
      const button = element("button", "node");
      button.type = "button";
      button.dataset.name = task.name;
      button.setAttribute("aria-pressed", String(task.name === selectedTask));
      button.append(element("span", "node-name", (isDemo && taskLabels[task.name]) || task.name));
      const status = element("span", "node-status");
      status.append(element("i", "dot " + statusClass(task.status)), document.createTextNode(labels[task.status] || task.status));
      button.append(status);
      button.addEventListener("click", () => {
        selectedTask = task.name;
        for (const node of stages.querySelectorAll(".node")) node.setAttribute("aria-pressed", String(node.dataset.name === selectedTask));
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
    detail.append(element("p", "empty", "Selecciona una tarea del grafo."));
    return;
  }
  detail.append(element("div", "detail-name", task.name), badge(task.status));
  const list = element("dl", "detail-list");
  for (const [label, value] of [
    ["Duración", duration(task.elapsed_seconds)],
    ["Caché", reasonLabels[task.cache_reason] || task.cache_reason || "—"],
    ["Dependencias", task.dependencies === null ? "Sin registro" : task.dependencies.length ? task.dependencies.join(", ") : "Ninguna"],
    ["Bloqueada por", task.blocked_by?.join(", ") || "—"],
    ["Archivos de salida", task.outputs.join(", ") || "Ninguno"]
  ]) {
    const row = element("div");
    row.append(element("dt", "", label), element("dd", "", value));
    list.append(row);
  }
  detail.append(list);
  if (task.attempts?.length) {
    const section = element("section", "task-attempts");
    section.append(element("h3", "task-logs-title", "Intentos"));
    const attemptLabels = {succeeded: "Correcto", failed: "Fallido", timeout: "Tiempo agotado", interrupted: "Interrumpido"};
    const items = element("ol", "attempt-list");
    for (const attempt of task.attempts) {
      const code = attempt.returncode === null ? "" : ` · código ${attempt.returncode}`;
      items.append(element("li", "", `${attempt.number}. ${attemptLabels[attempt.status] || attempt.status}${code} · ${duration(attempt.elapsed_seconds)}`));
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
  panel.setAttribute("aria-label", "Salida guardada de la tarea");
  function header() {
    const heading = element("div", "log-controls");
    heading.append(element("h3", "task-logs-title", "Salida de tarea"));
    if (task.attempts?.length) {
      const label = element("label", "log-select-label", "Intento ");
      const select = element("select");
      const all = element("option", "", "Todos");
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
      const refresh = element("button", "secondary", "Actualizar salida");
      refresh.type = "button";
      refresh.addEventListener("click", () => fetchLogs());
      heading.append(refresh);
    }
    return heading;
  }
  const content = element("div", "log-content");
  const feedback = element("p", "log-note");
  content.append(element("p", "log-empty", "Cargando registros…"));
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
      if (!response.ok) throw new Error(result.error || "No se pudieron cargar los registros.");
      if (!panel.isConnected || request !== logRequest || (automatic && !byId("auto-refresh").checked)) return;
      feedback.textContent = result.status === "running" ? "La tarea sigue en curso."
        : task.status === "running" ? "La tarea terminó. Actualiza el historial para ver su estado final." : "";
      const signature = JSON.stringify(result);
      if (signature === previous) return;
      previous = signature;
      rememberLogScroll(panel);
      content.replaceChildren();
      if (!result.streams.length) {
        const message = task.status === "cached" ? "Resultado reutilizado de caché; no hay salida nueva."
          : result.status === "running" ? "Los registros todavía no están disponibles."
          : "No hay salida guardada para esta tarea en esta ejecución.";
        content.append(element("p", "log-empty", message));
      }
      for (const stream of result.streams) {
        const block = element("section", "log-stream");
        block.append(element("h4", "", stream.name === "stderr" ? "Errores" : "Salida estándar"));
        const output = element("pre");
        output.dataset.stream = stream.name;
        output.setAttribute("aria-label", stream.name === "stderr" ? "stderr" : "stdout");
        output.textContent = stream.text || "(Sin salida)";
        block.append(output);
        if (stream.truncated) block.append(element("p", "log-note", "Se muestran los últimos 64 KB de la selección."));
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

function renderHistory(run) {
  byId("verify-button").disabled = !run || run.status === "running";
  const body = byId("history");
  body.replaceChildren();
  byId("run-count").textContent = runs.length + (runs.length === 1 ? " registro" : " registros");
  if (!runs.length) {
    const row = element("tr");
    const cell = element("td", "empty", "Todavía no hay ejecuciones. Ejecuta un flujo con Runledger y actualiza el historial.");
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
    button.setAttribute("aria-label", "Ver ejecución " + item.id.slice(0, 8));
    button.setAttribute("aria-current", item.id === run?.id ? "true" : "false");
    button.addEventListener("click", () => {
      selectRun(item.id);
      const replacement = Array.from(byId("history").querySelectorAll("button")).find((entry) => entry.textContent === item.id.slice(0, 8));
      replacement?.focus({preventScroll: true});
    });
    id.append(button);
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

async function requestVerification() {
  const run = currentRun();
  if (!run || run.status === "running") return;
  const request = ++verifyRequest;
  const target = byId("verify-result");
  target.replaceChildren(element("p", "log-note", "Comprobando entradas y salidas…"));
  byId("verify-button").disabled = true;
  try {
    const response = await fetch("/api/verify?" + new URLSearchParams({run: run.id}).toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo verificar la ejecución.");
    if (request !== verifyRequest) return;
    const statuses = {verified: "Archivos verificados", changed: "Hay archivos que ya no coinciden",
      incomplete: "La ejecución está incompleta", no_outputs: "Sin salidas registradas",
      unverifiable: "Faltan datos para verificar"};
    target.replaceChildren(element("p", "compare-summary", statuses[result.status] || result.status),
      element("p", "log-note", "Ejecución " + run.id.slice(0, 8)));
    const fileStatuses = {match: "Coincide", changed: "Cambió", missing: "Ausente", unreadable: "No se pudo leer"};
    for (const [label, files] of [["Entradas", result.inputs], ["Salidas", result.files]]) {
      if (!files.length) continue;
      target.append(element("h3", "", label));
      const list = element("ul", "impact-list");
      for (const file of files) {
        list.append(element("li", "", `${file.task} · ${file.path} · ${fileStatuses[file.status] || file.status}`));
      }
      target.append(list);
    }
    if (result.unavailable_inputs.length) {
      target.append(element("p", "log-note", "Sin datos de entradas · " + result.unavailable_inputs.join(", ")));
    }
  } catch (error) {
    if (request === verifyRequest) target.replaceChildren(element("p", "log-note", error.message));
  } finally {
    if (request === verifyRequest) byId("verify-button").disabled = false;
  }
}

function updateCompareButton() {
  const before = byId("compare-before").value;
  const after = byId("compare-after").value;
  byId("compare-button").disabled = runs.length < 2 || !before || !after || before === after;
}

function resetComparison() {
  comparisonRequest++;
  byId("compare-result").replaceChildren();
  updateCompareButton();
}

function renderCompareChoices(preserveResult = false) {
  const before = byId("compare-before"), after = byId("compare-after");
  const previousBefore = before.value, previousAfter = after.value;
  for (const select of [before, after]) {
    select.replaceChildren();
    select.disabled = runs.length < 2;
    for (const run of runs) {
      const option = element("option", "", run.id.slice(0, 8) + " · " + dateLabel(run.started_at));
      option.value = run.id;
      select.append(option);
    }
  }
  if (runs.length >= 2) {
    before.value = runs.some((run) => run.id === previousBefore) ? previousBefore : runs[1].id;
    after.value = runs.some((run) => run.id === previousAfter) ? previousAfter : runs[0].id;
  }
  if (!preserveResult || previousBefore !== before.value || previousAfter !== after.value) resetComparison();
  if (runs.length < 2) {
    byId("compare-result").replaceChildren();
    byId("compare-result").append(element("p", "log-empty", "Se necesitan al menos dos ejecuciones."));
  }
}

function renderComparison(result) {
  const target = byId("compare-result");
  target.replaceChildren();
  const changed = result.tasks.filter((task) => task.change === "changed").length;
  const added = result.tasks.filter((task) => task.change === "added").length;
  const removed = result.tasks.filter((task) => task.change === "removed").length;
  target.append(element("p", "compare-summary",
    changed + " tareas cambiaron · " + added + " añadidas · " + removed + " eliminadas"));
  if (!result.workflow.available) {
    target.append(element("p", "log-note", "No hay datos suficientes para comparar el archivo del flujo."));
  } else if (result.workflow.changed) {
    target.append(element("p", "log-note", "El archivo del flujo cambió."));
  }
  if (result.run_fields.length) {
    target.append(element("p", "log-note", "Datos de ejecución que cambiaron " +
      result.run_fields.map((field) => fieldLabels[field] || field).join(", ")));
  }
  const wrap = element("div", "table-wrap");
  const table = element("table", "compare-table");
  const head = element("thead"), headings = element("tr");
  for (const title of ["Tarea", "Cambio", "Anterior", "Posterior", "Detalle"]) {
    headings.append(element("th", "", title));
  }
  head.append(headings);
  const body = element("tbody");
  for (const task of result.tasks) {
    const row = element("tr");
    const before = element("td"), after = element("td"), detail = element("td");
    before.append(task.before_status ? badge(task.before_status) : document.createTextNode("—"));
    after.append(task.after_status ? badge(task.after_status) : document.createTextNode("—"));
    if (task.fields.length) {
      detail.append(element("div", "", task.fields.map((field) => fieldLabels[field] || field).join(", ")));
    }
    for (const [field, paths] of Object.entries(task.paths)) {
      detail.append(element("div", "compare-paths", (fieldLabels[field] || field) + " · " + paths.join(", ")));
    }
    if (task.provenance_unavailable) {
      detail.append(element("div", "compare-paths", "Procedencia incompleta"));
    }
    row.append(element("td", "compare-task", task.name),
      element("td", "", changeLabels[task.change] || task.change), before, after, detail);
    body.append(row);
  }
  table.append(head, body);
  wrap.append(table);
  target.append(wrap);
  const download = element("a", "comparison-download", "Descargar comparación en Markdown");
  download.href = "/api/diff.md?" + new URLSearchParams({before: result.before, after: result.after}).toString();
  download.download = "runledger-comparison.md";
  target.append(download);
}

function render() {
  const run = currentRun();
  renderMetrics(run);
  renderGraph(run);
  renderDetail(run);
  renderHistory(run);
}

async function requestImpact(mode = "paths") {
  const target = byId("impact-result");
  const paths = byId("impact-paths").value.split(/\r?\n/).filter((path) => path.length > 0);
  const base = byId("impact-base").value.trim();
  if (mode === "base" && !base) {
    target.replaceChildren(element("p", "log-empty", "Indica una referencia Git."));
    return;
  }
  if (mode === "paths" && !paths.length) {
    target.replaceChildren(element("p", "log-empty", "Indica al menos una ruta."));
    return;
  }
  const query = new URLSearchParams();
  if (mode === "git") query.set("git", "1");
  else if (mode === "base") query.set("base", base);
  else for (const path of paths) query.append("path", path);
  const request = ++impactRequest;
  target.replaceChildren(element("p", "log-empty", "Consultando impacto…"));
  try {
    const response = await fetch("/api/impact?" + query.toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudo consultar el impacto.");
    if (request !== impactRequest) return;
    target.replaceChildren(element("p", "compare-summary", result.tasks.length + " tareas potencialmente afectadas"));
    if (result.workflow_changed) {
      target.append(element("p", "log-note", "El archivo del flujo cambió. Se incluyen todas las tareas seleccionadas."));
    }
    const list = element("ul", "impact-list");
    for (const task of result.tasks) {
      const reasons = [
        ...task.inputs.map((path) => "entrada " + path),
        ...task.outputs.map((path) => "salida " + path),
        ...task.dependencies.map((name) => "depende de " + name)
      ];
      if (result.workflow_changed) reasons.push("flujo modificado");
      list.append(element("li", "", task.name + " · " + reasons.join(", ")));
    }
    if (result.tasks.length) target.append(list);
    if (result.unmatched.length) {
      target.append(element("p", "log-note", "Sin declaración en el flujo · " + result.unmatched.join(", ")));
    }
  } catch (error) {
    if (request === impactRequest) target.replaceChildren(element("p", "log-empty", error.message));
  }
}

function notice(message) {
  byId("notice").textContent = message;
}

async function load(preferred = null, automatic = false) {
  const request = ++stateRequest;
  const response = await fetch("/api/state");
  if (!response.ok) throw new Error("No se pudo cargar el historial.");
  const state = await response.json();
  if (request !== stateRequest || (automatic && !byId("auto-refresh").checked)) return;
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
  runs = state.runs;
  token = state.token || "";
  isDemo = state.can_run !== false;
  byId("impact-panel").hidden = !state.can_analyze;
  byId("impact-git").hidden = isDemo;
  byId("impact-base-group").hidden = isDemo;
  if (isDemo && !byId("impact-paths").value) byId("impact-paths").value = "measurements.csv";
  byId("run-actions").hidden = !isDemo;
  byId("project-context").textContent = isDemo ? "PROYECTO DE DEMOSTRACIÓN" : "PROYECTO LOCAL · " + state.project;
  byId("project-subtitle").textContent = isDemo
    ? "Explora el flujo de tareas y el historial de resultados."
    : "Consulta las ejecuciones y dependencias de tu proyecto en modo de solo lectura.";
  byId("footer").textContent = isDemo ? "Runledger · Datos de demostración locales" : "Runledger · Proyecto local de solo lectura";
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
  byId("auto-status").textContent = enabled ? "El historial se actualiza cada 3 segundos mientras esta pestaña está visible." : "";
  if (!enabled || document.hidden) return;
  autoTimer = setTimeout(async () => {
    try {
      await load(null, true);
      await refreshVisibleLogs?.();
    } catch (error) {
      if (byId("auto-refresh").checked) byId("auto-status").textContent = "No se pudo actualizar. Se volverá a intentar.";
      autoTimer = setTimeout(scheduleAutoRefresh, 3000);
      return;
    }
    scheduleAutoRefresh();
  }, 3000);
}

byId("auto-refresh").addEventListener("change", scheduleAutoRefresh);
document.addEventListener("visibilitychange", scheduleAutoRefresh);

byId("verify-button").addEventListener("click", requestVerification);
byId("impact-form").addEventListener("submit", (event) => {
  event.preventDefault();
  requestImpact();
});
byId("impact-git").addEventListener("click", () => requestImpact("git"));
byId("impact-compare-base").addEventListener("click", () => requestImpact("base"));
function resetImpact() {
  impactRequest++;
  byId("impact-result").replaceChildren();
}
byId("impact-paths").addEventListener("input", resetImpact);
byId("impact-base").addEventListener("input", resetImpact);
byId("compare-before").addEventListener("change", resetComparison);
byId("compare-after").addEventListener("change", resetComparison);
byId("compare-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const before = byId("compare-before").value, after = byId("compare-after").value;
  if (!before || !after || before === after) return;
  const request = ++comparisonRequest;
  const target = byId("compare-result");
  target.replaceChildren(element("p", "log-empty", "Comparando ejecuciones…"));
  byId("compare-button").disabled = true;
  try {
    const response = await fetch("/api/diff?" + new URLSearchParams({before, after}).toString());
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudieron comparar las ejecuciones.");
    if (request === comparisonRequest) renderComparison(result);
  } catch (error) {
    if (request === comparisonRequest) target.replaceChildren(element("p", "log-empty", error.message));
  } finally {
    if (request === comparisonRequest) updateCompareButton();
  }
});

byId("run-button").addEventListener("click", async () => {
  const button = byId("run-button");
  button.disabled = true;
  button.querySelector("span").textContent = "Ejecutando…";
  notice("");
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Runledger-Token": token},
      body: JSON.stringify({fresh: byId("fresh").checked})
    });
    const result = await response.json();
    if (!response.ok || result.status !== "succeeded") throw new Error(result.error || "La ejecución falló.");
    selectedTask = null;
    await load(result.id);
    notice("Ejecución completada y guardada en el historial.");
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
    button.querySelector("span").textContent = "Ejecutar flujo";
  }
});

byId("refresh").addEventListener("click", async () => {
  const button = byId("refresh");
  button.disabled = true;
  notice("");
  try {
    await load();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
  }
});

byId("run-button").disabled = true;
load().then(() => { byId("run-button").disabled = false; }).catch((error) => notice(error.message));
new ResizeObserver(() => requestAnimationFrame(drawEdges)).observe(byId("graph"));
