"use strict";

const byId = (id) => document.getElementById(id);
const labels = {
  succeeded: "Correcta", cached: "En caché", restored: "Restaurada",
  resumed: "Reanudada", failed: "Fallida", running: "En curso", interrupted: "Interrumpida"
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
let selectedRun = null;
let selectedTask = null;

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
  if (!run.started_at || !run.finished_at) return null;
  return Math.max(0, (Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000);
}

function dateLabel(value) {
  if (!value) return "—";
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
    for (const dependency of task.dependencies) {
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
  if (!run) return;
  const depths = new Map();
  const tasks = new Map(run.tasks.map((task) => [task.name, task]));
  function depth(name, visiting = new Set()) {
    if (depths.has(name)) return depths.get(name);
    if (visiting.has(name) || !tasks.has(name)) return 0;
    visiting.add(name);
    const dependencies = tasks.get(name).dependencies;
    const value = dependencies.length ? 1 + Math.max(...dependencies.map((dep) => depth(dep, new Set(visiting)))) : 0;
    depths.set(name, value);
    return value;
  }
  const groups = [];
  for (const task of run.tasks) (groups[depth(task.name)] ||= []).push(task);
  if (!run.tasks.some((task) => task.name === selectedTask)) selectedTask = run.tasks.at(-1)?.name;
  groups.forEach((group, index) => {
    const stage = element("div", "stage");
    stage.append(element("span", "stage-label", "ETAPA " + String(index + 1).padStart(2, "0")));
    for (const task of group) {
      const button = element("button", "node");
      button.type = "button";
      button.dataset.name = task.name;
      button.setAttribute("aria-pressed", String(task.name === selectedTask));
      button.append(element("span", "node-name", taskLabels[task.name] || task.name));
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
  detail.replaceChildren();
  const task = run?.tasks.find((item) => item.name === selectedTask);
  if (!task) return;
  detail.append(element("div", "detail-name", task.name), badge(task.status));
  const list = element("dl", "detail-list");
  for (const [label, value] of [
    ["Duración", duration(task.elapsed_seconds)],
    ["Caché", reasonLabels[task.cache_reason] || task.cache_reason || "—"],
    ["Dependencias", task.dependencies.length ? task.dependencies.join(", ") : "Ninguna"],
    ["Archivos de salida", task.outputs.join(", ") || "Ninguno"]
  ]) {
    const row = element("div");
    row.append(element("dt", "", label), element("dd", "", value));
    list.append(row);
  }
  detail.append(list);
}

function renderHistory(run) {
  const body = byId("history");
  body.replaceChildren();
  byId("run-count").textContent = runs.length + (runs.length === 1 ? " registro" : " registros");
  for (const item of runs) {
    const row = element("tr", item.id === run?.id ? "selected" : "");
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

function render() {
  const run = currentRun();
  renderMetrics(run);
  renderGraph(run);
  renderDetail(run);
  renderHistory(run);
}

function notice(message) {
  byId("notice").textContent = message;
}

async function load(preferred = null) {
  const response = await fetch("/api/state");
  if (!response.ok) throw new Error("No se pudo cargar el historial.");
  const state = await response.json();
  runs = state.runs;
  token = state.token;
  selectedRun = preferred || selectedRun || runs[0]?.id;
  render();
}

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

byId("run-button").disabled = true;
load().then(() => { byId("run-button").disabled = false; }).catch((error) => notice(error.message));
new ResizeObserver(() => requestAnimationFrame(drawEdges)).observe(byId("graph"));
