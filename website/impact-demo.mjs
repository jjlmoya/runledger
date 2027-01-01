// Display only the sanitized results of recorded workflow runs.
const statuses = {
  cached: {label: "Reused", detail: "The inputs and saved result matched."},
  succeeded: {label: "Executed", detail: "The task ran and produced its result."},
  failed: {label: "Failed", detail: "The task could not complete."},
  skipped: {label: "Skipped", detail: "A prerequisite did not complete."},
};

export function scenarioView(scenario, baseline, version = "after") {
  if (!scenario || !baseline || !Array.isArray(scenario.tasks)) throw new Error("Invalid scenario");
  const tasks = scenario.tasks.map(task => ({name: task.name, status: task.status,
    ...(statuses[task.status] || {label: task.status, detail: "Recorded task state."})}));
  const before = version === "before";
  const report = before ? baseline.report : scenario.report;
  return {tasks, status: scenario.status, report,
    note: before ? "Report from the successful baseline run." : report === null
      ? "This run produced no new report. The previous report remains available under Before change."
      : "Report from this recorded run."};
}

// The sample report is a Markdown table. Keep its values as text when rendering.
export function reportView(report) {
  if (report === null) return null;
  const lines = report.split("\n");
  const rows = lines.filter(line => line.startsWith("|")).slice(2).map(line => {
    const cells = line.split("|").slice(1, -1).map(cell => cell.trim());
    return {cells: cells.map(cell => cell.replaceAll("**", "")), total: cells[0]?.startsWith("**")};
  });
  return {title: lines.find(line => line.startsWith("# "))?.slice(2) || "Report", rows,
    note: lines.filter(line => line && !line.startsWith("# ") && !line.startsWith("|")).join("\n")};
}

function initialize() {
  const element = id => document.getElementById(id);
  const choices = element("choices"), after = element("after"), before = element("before");
  let scenarios = [], current, version = "after";

  function render() {
    const view = scenarioView(current, scenarios[0], version);
    element("impact-status").textContent = view.status === "succeeded" ? "Run succeeded" : "Run failed";
    element("impact-status").className = `status-pill ${view.status}`;
    element("impact-description").textContent = current.description;
    const cards = view.tasks.map((task, index) => {
      const card = document.createElement("article");
      card.className = "task-card";
      const title = document.createElement("h3");
      title.textContent = task.name === "run" ? "Build report" : "Publish report";
      const badge = document.createElement("span");
      badge.className = `status-pill ${task.status}`;
      badge.textContent = task.label;
      const detail = document.createElement("p");
      detail.textContent = task.detail;
      card.append(title, badge, detail);
      if (index) card.setAttribute("aria-label", "Publish report, depends on build report");
      return card;
    });
    element("impact-tasks").replaceChildren(...cards);
    element("report-note").textContent = view.note;
    const content = element("report-content"), report = reportView(view.report);
    if (!report) {
      content.textContent = "No new report was produced.";
    } else {
      const title = document.createElement("h3");
      title.textContent = report.title;
      const table = document.createElement("table");
      const header = table.createTHead().insertRow();
      for (const name of ["Product", "Units"]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = name;
        header.append(cell);
      }
      const body = table.createTBody();
      for (const row of report.rows) {
        const tr = body.insertRow();
        if (row.total) tr.className = "report-total";
        for (const value of row.cells) tr.insertCell().textContent = value;
      }
      const note = document.createElement("p");
      note.textContent = report.note;
      content.replaceChildren(title, table, ...(report.note ? [note] : []));
    }
    after.setAttribute("aria-pressed", String(version === "after"));
    before.setAttribute("aria-pressed", String(version === "before"));
  }

  for (const [button, selected] of [[after, "after"], [before, "before"]]) {
    button.addEventListener("click", () => { version = selected; render(); });
  }
  fetch("impact-demo.json").then(response => {
    if (!response.ok) throw new Error("Scenarios unavailable");
    return response.json();
  }).then(data => {
    if (!Array.isArray(data) || data.length < 2) throw new Error("Invalid scenarios");
    scenarios = data;
    for (const scenario of scenarios) {
      const label = document.createElement("label");
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "change";
      radio.value = scenario.key;
      radio.checked = scenario.key === "sales";
      if (radio.checked) current = scenario;
      radio.addEventListener("change", () => { current = scenario; version = "after"; render(); });
      const title = document.createElement("span");
      title.textContent = scenario.title;
      label.append(radio, title);
      choices.append(label);
    }
    current ||= scenarios[0];
    choices.disabled = after.disabled = before.disabled = false;
    element("load-status").hidden = true;
    render();
  }).catch(() => {
    element("load-status").textContent = "Could not load scenarios. Open the example report from the guide below.";
  });
}

if (typeof document !== "undefined") initialize();
