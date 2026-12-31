const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../runledger/dashboard_assets/dashboard.js"), "utf8");

test("graph scroll hint and keyboard focus follow actual overflow", () => {
  const f = fixture();
  const viewport = f.element("graph-viewport"), hint = f.element("graph-scroll-hint");
  const attributes = new Map();
  viewport.setAttribute = (key, value) => attributes.set(key, value);
  viewport.removeAttribute = (key) => attributes.delete(key);
  viewport.scrollWidth = 440; viewport.clientWidth = 300;
  f.evaluate('runs = [{id: "run", tasks: [{name: "build"}]}]; selectedRun = "run"; updateGraphScroll()');
  assert.equal(hint.hidden, false);
  assert.equal(viewport.tabIndex, 0);
  assert.equal(attributes.get("aria-describedby"), "graph-scroll-hint");
  viewport.clientWidth = 440;
  f.evaluate("updateGraphScroll()");
  assert.equal(hint.hidden, true);
  assert.equal(viewport.tabIndex, -1);
  assert.equal(attributes.has("aria-describedby"), false);
  f.evaluate('locale = "en"');
  assert.equal(f.evaluate('tr("Desplázate horizontalmente para ver más tareas.")'), "Scroll horizontally to see more tasks.");
});

test("portable comparison context fields have localized labels", () => {
  const f = fixture();
  f.evaluate('locale = "en"');
  assert.equal(f.evaluate('tr(fieldLabels.workflow_file)'), "workflow file");
  assert.equal(f.evaluate('tr(fieldLabels.task_dependencies)'), "task dependencies");
  f.evaluate('locale = "es"');
  assert.equal(f.evaluate('tr(fieldLabels.task_dependencies)'), "dependencias de tareas");
});

test("unrecorded planned tasks have a localized comparison badge", () => {
  const f = fixture();
  f.document.createElement = () => ({});
  f.evaluate('locale = "en"');
  assert.equal(f.evaluate('badge("not_recorded").textContent'), "Not recorded");
  f.evaluate('locale = "es"');
  assert.equal(f.evaluate('badge("not_recorded").textContent'), "Sin registro");
});

test("diagnosis distinguishes failed prerequisites from recorded skips", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  const target = new Element();
  f.element("diagnose-result").append = (...items) => target.append(...items);
  f.element("diagnose-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.context.sample = {issues: [{name: "publish", status: "not_recorded", prerequisite_failures: ["build"],
    prerequisites_unresolved: true}]};
  f.evaluate('locale = "en"; renderDiagnosis(sample)');
  assert.match(target.children[0].children[0].textContent, /publish · Not recorded/);
  assert.match(target.children[0].children[1].textContent, /Failed or interrupted prerequisites · build · Incomplete causes/);
});

test("diagnosis explains a run-level interruption without failed tasks", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  const target = new Element();
  f.element("diagnose-result").append = (...items) => target.append(...items);
  f.element("diagnose-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.context.sample = {issues: [], interruption: "fingerprint_unverified", interruption_tasks: [{name: "build", paths: ["source.csv"], variables: ["API_TOKEN"]}]};
  f.evaluate('locale = "en"; renderDiagnosis(sample)');
  assert.equal(target.children[0].textContent, "Run interruption · Final task fingerprints could not be verified");
  assert.equal(target.children[1].textContent, "build · source.csv");
  assert.equal(target.children[2].textContent, "Variables · API_TOKEN");
});

test("diagnosis shows the missing working directory in English", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    addEventListener() {}
  }
  const target = new Element();
  f.element("diagnose-result").append = (...items) => target.append(...items);
  f.element("diagnose-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.context.sample = {issues: [{name: "build", status: "failed", failure_kind: "unavailable_working_directory",
    details: {directory_status: "missing", directory: "services/api"}}]};
  f.evaluate('locale = "en"; renderDiagnosis(sample)');
  assert.match(target.children[0].children[0].textContent, /Working directory unavailable/);
  assert.equal(target.children[0].children[1].textContent, "Missing working directory · services/api");
});

test("failure diagnosis discards stale runs and renders localized causes", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    addEventListener() {}
  }
  const target = new Element();
  f.element("diagnose-result").append = (...items) => target.append(...items);
  f.element("diagnose-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.evaluate('locale = "en"; runs = [{id: "first", status: "failed"}, {id: "second", status: "failed"}]; selectedRun = "first"; syncDiagnosis(currentRun());');
  let resolve;
  f.context.fetch = (url) => {
    assert.match(url, /run=first/);
    return new Promise((done) => {resolve = done;});
  };
  const pending = f.evaluate("requestDiagnosis()");
  f.evaluate('selectedRun = "second"; syncDiagnosis(currentRun());');
  resolve({ok: true, json: async () => ({issues: []})});
  await pending;
  assert.equal(f.evaluate("lastDiagnosis"), null);
  f.context.fetch = async () => ({ok: true, json: async () => ({issues: [
    {name: "build", status: "failed", failure_kind: "exit_code", returncode: 7,
      details: {files: [{path: "input.csv", code: "input_missing"}]}},
    {name: "changed", status: "failed", failure_kind: "snapshot_changed",
      details: {fields: ["inputs"], paths: ["data.csv"], dependencies: {build: ["out.csv"]}}},
    {name: "compile", status: "failed", failure_kind: "unavailable_executable",
      details: {executable: "compiler.exe"}},
    {name: "report", status: "skipped", causes: ["build"], causes_unresolved: false}
  ]})});
  await f.evaluate("requestDiagnosis()");
  assert.match(target.children[0].children[0].textContent, /build · Failed · Command failed · Exit code 7/);
  assert.match(target.children[0].children[1].textContent, /Local details · Files · input.csv \(Missing file\)/);
  assert.match(target.children[1].children[2].textContent, /Files · data.csv/);
  assert.match(target.children[1].children[3].textContent, /Dependencies · build · out.csv/);
  assert.match(target.children[2].children[0].textContent, /compile · Failed · Executable unavailable/);
  assert.match(target.children[2].children[1].textContent, /Local details · Executable unavailable · compiler.exe/);
  assert.match(target.children[3].children[1].textContent, /Recorded causes · build/);
  f.evaluate('locale = "es"; renderDiagnosis(lastDiagnosis);');
  assert.match(target.children[2].children[1].textContent, /Ejecutable no disponible · compiler.exe/);
  assert.match(target.children[3].children[1].textContent, /Causas registradas/);
  assert.equal(f.element("diagnose-button").disabled, false);
});

test("selected run shows a localized interruption reason", () => {
  const f = fixture();
  f.evaluate('locale = "en"; originalMetrics({status: "interrupted", interruption: "run_timeout", tasks: []})');
  assert.equal(f.element("metric-status-detail").textContent, "Run time limit reached");
  f.evaluate('locale = "es"; originalMetrics({status: "interrupted", interruption: "cancel_requested", tasks: []})');
  assert.equal(f.element("metric-status-detail").textContent, "Cancelación solicitada");
  f.evaluate('locale = "en"; originalMetrics({status: "interrupted", interruption: "workflow_changed", tasks: []})');
  assert.equal(f.element("metric-status-detail").textContent, "Workflow file changed");
  f.evaluate('originalMetrics({status: "interrupted", interruption: "outputs_changed", tasks: [], changed_outputs: {build: ["out.txt"]}})');
  assert.equal(f.element("metric-status-detail").textContent, "Outputs changed before the run finished · build · out.txt");
  f.evaluate('originalMetrics({status: "interrupted", interruption: "fingerprint_unverified", tasks: []})');
  assert.equal(f.element("metric-status-detail").textContent, "Final task fingerprints could not be verified");
  f.evaluate('originalMetrics({status: "interrupted", interruption: "fingerprint_unverified", tasks: [], fingerprint_checks: [{name: "build", paths: ["source.csv"]}]})');
  assert.equal(f.element("metric-status-detail").textContent, "Final task fingerprints could not be verified · build · source.csv");
  f.evaluate('locale = "es"; originalMetrics({status: "succeeded", tasks: []})');
  assert.equal(f.element("metric-status-detail").textContent, "Ejecución seleccionada");
});

test("task budget shows regressions and ignores stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  const target = new Element();
  f.element("task-budget-result").append = (...items) => target.append(...items);
  f.element("task-budget-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.element("compare-before").value = "a";
  f.element("compare-after").value = "b";
  f.element("task-budget-limit").value = "0.5";
  f.evaluate("locale = 'en'");
  let resolve;
  f.context.fetch = (url) => {
    assert.match(url, /before=a&after=b&limit=0.500000/);
    return new Promise((done) => {resolve = done;});
  };
  const pending = f.evaluate("requestTaskBudget()");
  f.evaluate("resetTaskBudget()");
  resolve({ok: true, json: async () => ({status: "regressed", tasks: [{name: "build", delta_seconds: 2, regressed: true}]})});
  await pending;
  assert.equal(target.children.length, 0);
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "regressed", tasks: [
    {name: "build", delta_seconds: 2, regressed: true}, {name: "other", delta_seconds: -1, regressed: false}]})});
  await f.evaluate("requestTaskBudget()");
  assert.match(target.children[0].textContent, /Budget exceeded/);
  assert.match(target.children[1].textContent, /build · \+2.00 s · Budget exceeded/);
  assert.match(target.children[2].textContent, /other · −1.00 s/);
});

test("workflow readiness shows localized hints and ignores stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  const target = new Element();
  f.element("doctor-result").append = (...items) => target.append(...items);
  f.element("doctor-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.evaluate("canAnalyze = true; locale = 'en';");
  let resolve;
  f.context.fetch = () => new Promise((done) => {resolve = done;});
  const pending = f.evaluate("requestDoctor()");
  const oldResolve = resolve;
  f.context.fetch = async (url) => {
    assert.equal(url, "/api/doctor");
    return {ok: true, json: async () => ({status: "issues", task_count: 1, issues: [{
      task: "build", code: "working_directory_missing", path: "services/api",
      hints: {en: "Create directory", es: "Crea el directorio"}}]})};
  };
  await f.evaluate("requestDoctor()");
  oldResolve({ok: true, json: async () => ({status: "ready", task_count: 0, issues: []})});
  await pending;
  assert.match(target.children[0].textContent, /Prerequisites need attention/);
  assert.match(target.children[1].children[0].textContent, /services\/api/);
  assert.equal(target.children[1].children[1].textContent, "Create directory");
  f.evaluate("locale = 'es'; renderDoctor(lastDoctor);");
  assert.equal(target.children[1].children[1].textContent, "Crea el directorio");
  f.evaluate(`locale = 'en'; renderDoctor({status: 'ready', task_count: 1, issues: [], warnings: [{
    task: 'report', code: 'input_glob_empty', path: 'receipts/*.csv', hints: {en: 'Check the pattern', es: 'Revisa el patrón'}
  }]});`);
  assert.match(target.children[0].textContent, /Workflow ready with warnings/);
  assert.match(target.children[1].children[0].textContent, /Input pattern matched no files.*receipts\/\*\.csv/);
  assert.equal(target.children[1].children[1].textContent, "Check the pattern");
  assert.equal(f.element("doctor-button").disabled, false);
});

test("worker comparison draws proportional bars and ignores stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.attributes = {};}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute(key, value) {this.attributes[key] = value;}
  }
  const target = new Element();
  f.element("estimate-result").append = (...items) => target.append(...items);
  f.element("estimate-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.document.createElementNS = () => new Element();
  f.evaluate('runs = [{id: "first", status: "succeeded"}, {id: "second", status: "succeeded"}]; selectedRun = "first"; canAnalyze = true; syncEstimate(currentRun());');
  let resolve, url;
  f.context.fetch = (path) => {url = path; return new Promise((done) => {resolve = done;});};
  const pending = f.evaluate("requestEstimate(true)");
  assert.match(url, /run=first&scale_to=16/);
  assert.equal(f.element("scaling-button").disabled, true);
  f.evaluate('selectedRun = "second"; syncEstimate(currentRun());');
  resolve({ok: true, json: async () => ({status: "estimated", points: []})});
  await pending;
  assert.equal(f.evaluate("lastEstimate"), null);
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "estimated", points: [
    {jobs: 1, estimated_seconds: 10, speedup: 1, saved_seconds: null},
    {jobs: 2, estimated_seconds: 5, speedup: 2, saved_seconds: 5}]})});
  await f.evaluate("requestEstimate(true)");
  assert.equal(target.children[1].children[1].children[1].attributes.width, 1000);
  assert.equal(target.children[2].children[1].children[1].attributes.width, 500);
  assert.match(target.children[2].children[2].textContent, /2.00×/);
  assert.equal(f.element("scaling-button").disabled, false);
});

test("schedule estimates use selected workers and discard stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.attributes = {};}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute(key, value) {this.attributes[key] = value;}
  }
  const target = new Element();
  f.element("estimate-result").append = (...items) => target.append(...items);
  f.element("estimate-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.element("estimate-jobs").value = "4";
  f.document.createElement = () => new Element();
  f.document.createElementNS = () => new Element();
  f.evaluate('runs = [{id: "first", status: "succeeded"}, {id: "second", status: "succeeded"}]; selectedRun = "first"; canAnalyze = true; syncEstimate(currentRun());');
  let resolve, url;
  f.context.fetch = (path) => {url = path; return new Promise((done) => {resolve = done;});};
  const pending = f.evaluate("requestEstimate()");
  assert.match(url, /run=first&jobs=4/);
  f.evaluate('selectedRun = "second"; syncEstimate(currentRun());');
  resolve({ok: true, json: async () => ({status: "estimated", estimated_seconds: 4, tasks: []})});
  await pending;
  assert.equal(f.evaluate("lastEstimate"), null);
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "estimated", estimated_seconds: 4,
    serial_seconds: 8, speedup: 2, critical_path_seconds: 4, critical_path: ["build"], resource_seconds: {db: 3},
    tasks: [{name: "build", start_seconds: 1, finish_seconds: 4}]})});
  await f.evaluate("requestEstimate()");
  assert.equal(target.children[1].className, "timing-deltas");
  assert.ok(target.children[1].children.some((item) => item.textContent.includes("2.00×")));
  assert.ok(target.children[1].children.some((item) => item.textContent.includes("db")));
  const row = target.children[2];
  assert.equal(row.className, "timeline-row");
  assert.equal(row.children[1].children[1].attributes.x, 250);
  assert.equal(row.children[1].children[1].attributes.width, 750);
  f.listeners.get("estimate-jobs:change")();
  assert.equal(f.evaluate("lastEstimate"), null);
});

test("affected execution requires a current impact preview", async () => {
  const f = fixture();
  f.document.createElement = () => ({append() {}});
  f.element("impact-result").append = () => {};
  f.element("impact-paths").value = "input.txt";
  f.evaluate('canRun = true; canAnalyze = true; startDashboardRun = async (_, impact) => calls.push(impact);');
  f.context.fetch = async (url) => {
    if (url.startsWith("/api/plan?")) {
      const query = new URLSearchParams(url.split("?")[1]);
      assert.equal(query.get("path"), "input.txt");
      assert.equal(query.get("impact_sha256"), "a".repeat(64));
      return {ok: true, json: async () => ({tasks: []})};
    }
    assert.equal(url, "/api/impact?path=input.txt");
    return {ok: true, json: async () => ({tasks: [{name: "build", inputs: ["input.txt"], outputs: [], dependencies: []}],
      unmatched: [], selection_sha256: "a".repeat(64)})};
  };
  await f.evaluate("requestImpact()");
  assert.equal(f.element("run-affected").hidden, false);
  assert.equal(f.element("preview-affected").hidden, false);
  await f.listeners.get("preview-affected:click")();
  assert.equal(f.element("plan-panel").hidden, false);
  await f.listeners.get("run-affected:click")();
  assert.equal(f.calls[0].spec.paths[0], "input.txt");
  assert.equal(f.calls[0].sha, "a".repeat(64));
  f.listeners.get("impact-paths:input")();
  assert.equal(f.element("run-affected").hidden, true);
  assert.equal(f.element("plan-panel").hidden, true);
});

test("worker changes invalidate plans and reject invalid limits", () => {
  const f = fixture();
  f.evaluate('canAnalyze = true; targetsReady = true;');
  f.element("run-jobs").value = "17";
  f.listeners.get("run-jobs:input")();
  assert.equal(f.element("run-button").disabled, true);
  assert.equal(f.element("plan-button").disabled, true);
  f.element("run-jobs").value = "3";
  f.listeners.get("run-jobs:input")();
  assert.equal(f.element("run-button").disabled, false);
  assert.equal(f.element("plan-button").disabled, false);
});

test("plan renders resource-aware rounds separately from cache decisions", () => {
  const f = fixture();
  f.document.createElement = () => ({children: [], append(...items) {this.children.push(...items);}});
  const rows = [];
  f.element("plan-result").append = (...items) => rows.push(...items);
  f.evaluate('locale = "en"; renderPlan({tasks: [], schedule: {waves: [{tasks: ["a", "c"], resources: ["db"]}]}})');
  const card = rows[2].children[0];
  assert.equal(card.children[0].textContent, "Round 1");
  assert.deepEqual(card.children[1].children.map((chip) => chip.textContent), ["a", "c"]);
  assert.equal(card.children[2].textContent, "Resources · db");
});

test("resume preview and execution use the selected run instead of target controls", async () => {
  const f = fixture();
  const id = "a".repeat(32);
  f.context.crypto = {randomUUID: () => "b".repeat(32)};
  f.evaluate(`locale = "en"; canAnalyze = true; targetsReady = true; runs = [{id: "${id}", status: "failed"}]; selectedRun = "${id}"; load = async () => {};`);
  f.element("run-target").value = "other";
  f.element("fresh").checked = true;
  const requests = [];
  f.document.createElement = () => ({append() {}});
  f.context.fetch = async (url, options) => {
    requests.push({url, options});
    return {ok: true, json: async () => url.startsWith("/api/plan") ? {tasks: []} : {id, status: "succeeded"}};
  };
  await f.listeners.get("resume-preview:click")();
  assert.equal(requests[0].url, "/api/plan?fresh=0&jobs=1&resume=" + id);
  await f.listeners.get("resume-button:click")();
  assert.equal(requests[1].options.body, JSON.stringify({fresh: false, resume: id, jobs: 1}));
});

test("plan preview uses the selected target and discards stale results", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  f.document.createElement = () => new Element();
  const result = new Element();
  f.element("plan-result").append = (...items) => result.append(...items);
  f.element("plan-result").replaceChildren = (...items) => result.replaceChildren(...items);
  f.element("run-target").value = "publish";
  f.element("fresh").checked = true;
  f.evaluate('locale = "en"; canAnalyze = true; targetsReady = true; targetNames = new Set(["publish"])');
  let resolve;
  f.context.fetch = (url) => {
    assert.equal(url, "/api/plan?fresh=1&jobs=1&target=publish");
    return new Promise((done) => {resolve = done;});
  };
  const pending = f.evaluate("requestPlan()");
  assert.equal(f.element("plan-panel").hidden, false);
  f.listeners.get("run-target:change")();
  resolve({ok: true, json: async () => ({tasks: [{name: "publish", status: "execute", dependencies: ["build"]}]})});
  await pending;
  assert.equal(f.element("plan-panel").hidden, true);
  assert.equal(f.evaluate("lastPlan"), null);
  f.context.fetch = async () => ({ok: true, json: async () => ({tasks: [
    {name: "publish", status: "execute", reason: "forced", dependencies: ["build"]}
  ]})});
  await f.evaluate("requestPlan()");
  const row = result.children[0];
  assert.equal(row.children[1].textContent, "Will run");
  assert.match(row.children[3].textContent, /Depends on · build/);
});

test("plan explanations preserve scope, show changed fields and discard stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = [];}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  const target = new Element();
  f.document.createElement = () => new Element();
  f.element("plan-result").append = (...items) => target.append(...items);
  f.element("plan-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.element("run-target").value = "publish";
  f.evaluate(`locale = "en"; canAnalyze = true; targetsReady = true; targetNames = new Set(["publish"]);
    runs = [{id: "${"a".repeat(32)}", status: "succeeded", started_at: "2026-01-01T00:00:00Z"}];`);
  const tasks = [{name: "publish", status: "execute", reason: "missing_entry", dependencies: []}];
  const requests = [];
  f.context.fetch = async (url) => {requests.push(url); return {ok: true, json: async () => ({tasks})};};
  await f.evaluate("requestPlan()");
  assert.equal(f.element("plan-explain-form").hidden, false);
  assert.equal(f.element("plan-baseline").value, "a".repeat(32));
  const explanation = {baseline: "a".repeat(32), tasks: [{name: "publish", comparison: "different",
    fields: ["inputs"], paths: {inputs: ["data.csv"]}}]};
  f.context.fetch = async (url) => {requests.push(url); return {ok: true, json: async () => ({tasks, explanation})};};
  await f.evaluate("requestPlanExplanation()");
  const query = new URLSearchParams(requests[1].split("?")[1]);
  assert.equal(query.get("target"), "publish");
  assert.equal(query.get("against"), "a".repeat(32));
  const details = target.children[0].children.find((item) => item.className === "plan-explanation");
  assert.ok(details.children.some((item) => item.textContent === "Fingerprint changed"));
  assert.ok(details.children.some((item) => item.textContent.includes("data.csv")));
  let resolve;
  f.context.fetch = () => new Promise((done) => {resolve = done;});
  const pending = f.evaluate("requestPlanExplanation()");
  f.listeners.get("plan-baseline:change")();
  resolve({ok: true, json: async () => ({tasks, explanation})});
  await pending;
  assert.equal(f.evaluate("lastPlan.explanation"), undefined);
});

test("a running workflow can be cancelled with its own request key", async () => {
  const f = fixture();
  f.context.crypto = {randomUUID: () => "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"};
  f.evaluate('locale = "en"; token = "token"; targetsReady = true; targetNames = new Set(["publish"]); load = async (id) => calls.push(id)');
  f.element("run-target").value = "publish";
  let finish;
  const requests = [];
  f.context.fetch = (url, options) => {
    requests.push({url, options});
    if (url === "/api/run") return new Promise((resolve) => {finish = resolve;});
    return Promise.resolve({ok: true, json: async () => ({status: "cancellation_requested"})});
  };
  const running = f.listeners.get("run-button:click")();
  assert.equal(f.element("cancel-run").hidden, false);
  await f.listeners.get("cancel-run:click")();
  assert.equal(requests[0].options.headers["X-Runledger-Run-Key"], "a".repeat(32));
  assert.equal(requests[0].options.body, '{"fresh":false,"jobs":1,"targets":["publish"]}');
  assert.equal(requests[1].options.headers["X-Runledger-Run-Key"], "a".repeat(32));
  finish({ok: true, json: async () => ({id: "run-id", status: "interrupted"})});
  await running;
  assert.equal(f.element("cancel-run").hidden, true);
  assert.equal(f.element("notice").textContent, "Run interrupted and saved to history.");
});

test("target refresh preserves missing selections and prevents running them", async () => {
  const f = fixture();
  let options;
  f.document.createElement = () => ({dataset: {}});
  f.element("run-target").replaceChildren = (...items) => {options = items;};
  f.element("run-target").value = "removed";
  f.context.fetch = async () => ({ok: true, json: async () => ({targets: ["build"]})});
  await f.evaluate('locale = "en"; loadTargets()');
  assert.equal(options[2].value, "removed");
  assert.equal(options[2].disabled, true);
  assert.equal(f.element("run-button").disabled, true);
  f.element("run-target").value = "build";
  f.listeners.get("run-target:change")();
  assert.equal(f.element("run-button").disabled, false);
});

test("an opted-in project can run without showing demo controls", async () => {
  const f = fixture();
  f.context.fetch = async () => ({ok: true, json: async () => ({
    runs: [], can_run: true, is_demo: false, can_analyze: true, project: "example", token: "token"
  })});
  await f.evaluate('locale = "en"; load()');
  assert.equal(f.element("run-actions").hidden, false);
  assert.equal(f.element("impact-git").hidden, false);
  assert.equal(f.element("project-context").textContent, "LOCAL PROJECT · example");
  assert.equal(f.element("project-subtitle").textContent, "View and run your configured project workflow.");
  f.context.fetch = async () => ({ok: true, json: async () => ({
    runs: [], can_run: false, is_demo: false, can_analyze: true, project: "example"
  })});
  await f.evaluate('load()');
  assert.equal(f.element("run-actions").hidden, false);
  assert.equal(f.element("run-button").hidden, true);
});

function fixture() {
  const elements = new Map(), timers = new Map(), calls = [], listeners = new Map(), storage = new Map();
  let timerId = 0;
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, {
      checked: false, value: id === "run-jobs" ? "1" : "", textContent: "", dataset: {},
      addEventListener(type, callback) { listeners.set(id + ":" + type, callback); },
      setAttribute() {}, querySelector() { return element(id + ":child"); },
      contains() { return false; }, querySelectorAll() { return []; },
      replaceChildren() {},
    });
    return elements.get(id);
  };
  const document = {getElementById: element, documentElement: {}, querySelectorAll() { return []; },
    addEventListener() {}, hidden: false, activeElement: null};
  const localStorage = {getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value)};
  const context = vm.createContext({document, calls, console, URLSearchParams, localStorage,
    fetch: () => new Promise(() => {}),
    setTimeout: (callback, delay) => {const id = ++timerId; timers.set(id, {callback, delay}); return id;},
    clearTimeout: (id) => timers.delete(id),
    ResizeObserver: class {observe() {}}, requestAnimationFrame() {},
  });
  const evaluate = (code) => vm.runInContext(code, context);
  evaluate(source);
  evaluate(`const originalGraph = renderGraph, originalCompareChoices = renderCompareChoices, originalMetrics = renderMetrics, originalHistory = renderHistory;
    render = () => calls.push("render");
    renderMetrics = () => calls.push("metrics"); renderGraph = () => calls.push("graph");
    renderDetail = () => calls.push("detail"); renderHistory = () => calls.push("history");
    renderCompareChoices = () => calls.push("compare"); resetVerification = () => calls.push("verify");
    resetComparison = () => calls.push("resetCompare");`);
  const respond = (runs) => {context.fetch = async () => ({ok: true, json: async () => ({runs, can_run: false})});};
  return {context, document, element, timers, calls, evaluate, respond, listeners, storage};
}

test("reproducibility checks use the configured workflow and discard stale responses", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.textContent = "";}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
  }
  f.document.createElement = () => new Element();
  const target = new Element();
  f.element("verify-result").append = (...items) => target.append(...items);
  f.element("verify-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.evaluate('runs = [{id: "first", status: "succeeded"}]; selectedRun = "first"; canAnalyze = true;');
  let resolve, url;
  f.context.fetch = (path) => {url = path; return new Promise((done) => {resolve = done;});};
  const pending = f.evaluate("requestVerification(true)");
  assert.match(url, /workflow=1/);
  f.evaluate("verifyRequest++");
  resolve({ok: true, json: async () => ({status: "verified", inputs: [], files: [], unavailable_inputs: []})});
  await pending;
  assert.equal(target.children.length, 1);
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "changed", inputs: [], files: [],
    unavailable_inputs: [], reproducibility: {status: "changed", tasks: [{name: "build", status: "changed",
      reason: "fingerprint_changed", fields: ["argv"], paths: ["source.csv"]}]}})});
  await f.evaluate("requestVerification(true)");
  assert.equal(target.children[2].textContent, "Reproducibility");
  const card = target.children[3].children[0];
  assert.equal(card.children[0].textContent, "build");
  assert.equal(card.children[1].textContent, "Changed");
  assert.equal(card.children[2].textContent, "command");
  assert.equal(card.children[3].textContent, "Inputs · source.csv");
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "unverifiable", inputs: [], files: [],
    unavailable_inputs: [], reproducibility: {status: "unverifiable", tasks: [{name: "report", status: "unverifiable",
      reason: "dependency_unverifiable", dependencies: ["build"]}]}})});
  await f.evaluate("requestVerification(true)");
  const unavailable = target.children[3].children[0];
  assert.equal(unavailable.children[2].textContent, "Dependency could not be verified");
  assert.equal(unavailable.children[3].textContent, "Dependencies · build");
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "changed", inputs: [], files: [],
    unavailable_inputs: [], reproducibility: {status: "changed", tasks: [{name: "build", status: "changed",
      reason: "required_input_globs_missing", fields: ["glob_inputs"], patterns: ["*.csv"], paths: ["source.csv"]}]}})});
  await f.evaluate("requestVerification(true)");
  const missing = target.children[3].children[0];
  assert.equal(missing.children[2].textContent, "Input patterns matched no files");
  assert.equal(missing.children[4].textContent, "Input patterns matched no files · *.csv");
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "unverifiable", inputs: [], files: [],
    unavailable_inputs: [], reproducibility: {status: "unverifiable", tasks: [
      {name: "build", status: "unverifiable", reason: "snapshot_unavailable", files: [{path: "source", code: "input_not_file"}]},
      {name: "report", status: "unverifiable", reason: "working_directory_unavailable", directory_status: "missing", directory: "work"},
      {name: "compile", status: "unverifiable", reason: "unavailable_executable", executable: "compiler"}]}})});
  await f.evaluate("requestVerification(true)");
  assert.equal(target.children[3].children[0].children[3].textContent, "source · Not a file");
  assert.equal(target.children[3].children[1].children[3].textContent, "Missing working directory · work");
  assert.equal(target.children[3].children[2].children[2].textContent, "Executable unavailable");
  assert.equal(target.children[3].children[2].children[3].textContent, "compiler");
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "changed", inputs: [], files: [],
    unavailable_inputs: [], reproducibility: {status: "changed", reason: "workflow_changed", tasks: []}})});
  await f.evaluate("requestVerification(true)");
  assert.equal(target.children[3].textContent, "Workflow file changed");
  assert.equal(f.evaluate('tr("Archivo del flujo sin registrar")'), "Workflow file not recorded");
  f.evaluate("canAnalyze = false");
  f.context.fetch = () => {throw Error("must not fetch");};
  await f.evaluate("requestVerification(true)");
});

test("timeline draws scaled intervals and ignores responses for a previous selection", async () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.attributes = {}; this.dataset = {}; this.listeners = {};}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute(key, value) {this.attributes[key] = value;}
    addEventListener(type, callback) {this.listeners[type] = callback;}
    querySelectorAll() {return [];}
  }
  const target = new Element();
  f.element("timeline-result").append = (...items) => target.append(...items);
  f.element("timeline-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.document.createElement = () => new Element();
  f.document.createElementNS = () => new Element();
  f.evaluate(`runs = [{id: "first", status: "succeeded"}, {id: "second", status: "succeeded"}];
    selectedRun = "first"; isDemo = false; syncTimeline(currentRun());`);
  let resolve;
  f.context.fetch = () => new Promise((done) => {resolve = done;});
  const pending = f.evaluate("requestTimeline()");
  f.evaluate('selectedRun = "second"; syncTimeline(currentRun())');
  const data = {complete: true, peak_tasks: 2, busy_seconds: 4, idle_seconds: 1, wall_seconds: 5,
    tasks: [{name: "a", start_seconds: 1, end_seconds: 3, status: "succeeded"},
      {name: "b", start_seconds: 2, end_seconds: 4, status: "cached"}]};
  resolve({ok: true, json: async () => data});
  await pending;
  assert.equal(f.evaluate("lastTimeline"), null);
  assert.equal(f.element("timeline-button").disabled, false);
  f.context.fetch = async () => ({ok: true, json: async () => data});
  await f.evaluate("requestTimeline()");
  const rows = target.children.filter((node) => node.className === "timeline-row");
  assert.equal(rows.length, 2);
  assert.equal(rows[0].children[1].children[1].attributes.x, 200);
  assert.equal(rows[0].children[1].children[1].attributes.width, 400);
  assert.equal(rows[1].children[1].children[1].attributes.class, "interval cached");
});

test("automatic refresh preserves selection and avoids rebuilding unchanged details", async () => {
  const f = fixture();
  const first = {id: "first", status: "succeeded", tasks: []};
  const second = {id: "second", status: "running", tasks: []};
  f.respond([first]);
  await f.evaluate("load()");
  f.element("auto-refresh").checked = true;
  f.evaluate('selectedTask = "task"');
  f.calls.length = 0;
  f.respond([second, first]);
  await f.evaluate("load(null, true)");
  assert.equal(f.evaluate("selectedRun"), "first");
  assert.equal(f.evaluate("selectedTask"), "task");
  assert.deepEqual(f.calls, ["compare", "history"]);
  f.calls.length = 0;
  await f.evaluate("load(null, true)");
  assert.deepEqual(f.calls, ["metrics"]);
  f.respond([{...second, status: "succeeded"}, first]);
  f.evaluate('selectedRun = "second"');
  f.calls.length = 0;
  await f.evaluate("load(null, true)");
  assert.ok(f.calls.includes("graph") && f.calls.includes("detail"));
});

test("critical path is shown and highlights only its tasks", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.dataset = {};}
    append(...items) {this.children.push(...items);}
    replaceChildren() {this.children = [];}
    setAttribute() {}
    addEventListener() {}
  }
  f.document.createElement = () => new Element();
  f.document.createTextNode = (text) => text;
  const stages = f.element("stages");
  stages.children = [];
  stages.append = (...items) => stages.children.push(...items);
  stages.replaceChildren = () => {stages.children = [];};
  f.evaluate(`originalGraph({id: "abc", tasks: [
    {name: "a", status: "succeeded", dependencies: []},
    {name: "b", status: "cached", dependencies: []},
    {name: "end", status: "succeeded", dependencies: ["a"]}
  ], critical_path: {tasks: ["a", "end"], seconds: 1.25}})`);
  assert.equal(f.element("critical-path").hidden, false);
  assert.match(f.element("critical-path").textContent, /Critical path · 1.25 s · a → end/);
  const nodes = stages.children.flatMap((stage) => stage.children.slice(1));
  assert.deepEqual(nodes.map((node) => [node.dataset.name, node.className]),
    [["a", "node critical-node"], ["b", "node"], ["end", "node critical-node"]]);
  f.evaluate("originalGraph(null)");
  assert.equal(f.element("critical-path").hidden, true);
});

test("comparison displays measured timing changes and omits unavailable deltas", () => {
  const f = fixture();
  class Element {
    constructor() {this.childNodes = []; this.textContent = "";}
    append(...items) {this.childNodes.push(...items);}
    replaceChildren(...items) {this.childNodes = items;}
  }
  f.document.createElement = () => new Element();
  f.document.createTextNode = (text) => text;
  const target = new Element();
  f.context.target = target;
  f.element("compare-result").replaceChildren = (...items) => target.replaceChildren(...items);
  f.element("compare-result").append = (...items) => target.append(...items);
  f.evaluate(`renderComparison({before: "a", after: "b", workflow: {available: true}, run_fields: [],
    tasks: [{name: "build", change: "changed", fields: ["returncode"], paths: {},
      outcomes: {before: {returncode: 2}, after: {returncode: 3}}}],
    timing: {wall_delta_seconds: 1.5, critical_path_delta_seconds: null,
      tasks: [{name: "build", delta_seconds: -0.2}]}})`);
  const summary = target.childNodes.find((item) => item.className === "timing-deltas");
  assert.equal(summary.childNodes.length, 1);
  assert.match(summary.childNodes[0].textContent, /Wall time change · \+1.50 s/);
  const wrap = target.childNodes.find((item) => item.className === "table-wrap");
  const table = wrap.childNodes[0], row = table.childNodes[1].childNodes[0];
  assert.ok(row.childNodes[4].childNodes.some((item) => /exit code · 2 → 3/i.test(item.textContent)));
  assert.ok(row.childNodes[4].childNodes.some((item) => /Duration change · −200 ms/.test(item.textContent)));
});

test("live logs preserve scroll position and follow the end only when already there", async () => {
  const f = fixture();
  class Element {
    constructor(tag) {
      this.tag = tag; this.children = []; this.dataset = {}; this.isConnected = true;
      this.scrollTop = 0; this.scrollLeft = 0; this.scrollHeight = 500; this.clientHeight = 100;
    }
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute() {}
    addEventListener() {}
    querySelectorAll() {
      return this.children.flatMap((child) => child instanceof Element
        ? [...(child.tag === "pre" && child.dataset.stream ? [child] : []), ...child.querySelectorAll()]
        : []);
    }
  }
  f.document.createElement = (tag) => new Element(tag);
  f.element("auto-refresh").checked = true;
  let text = "first";
  f.context.fetch = async () => ({ok: true, json: async () => ({status: "running", streams: [{name: "stdout", text}]})});
  const detail = new Element("div");
  f.context.detail = detail;
  f.evaluate('showTaskLogs({id: "run"}, {name: "task", status: "running"}, detail)');
  await new Promise(setImmediate);
  let output = detail.querySelectorAll()[0];
  assert.equal(output.textContent, "first");
  output.scrollTop = 120; output.scrollLeft = 7;
  text = "second";
  await f.evaluate("refreshVisibleLogs()");
  output = detail.querySelectorAll()[0];
  assert.equal(output.textContent, "second");
  assert.equal(output.scrollTop, 120);
  assert.equal(output.scrollLeft, 7);
  output.scrollTop = 400;
  text = "third";
  await f.evaluate("refreshVisibleLogs()");
  output = detail.querySelectorAll()[0];
  assert.equal(output.scrollTop, 500);
  const previous = output;
  await f.evaluate("refreshVisibleLogs()");
  assert.equal(detail.querySelectorAll()[0], previous);
});

test("polling pauses when hidden or disabled and ignores an in-flight response", async () => {
  const f = fixture();
  f.element("auto-refresh").checked = true;
  f.evaluate("scheduleAutoRefresh()");
  assert.equal([...f.timers.values()][0].delay, 3000);
  f.document.hidden = true;
  f.evaluate("scheduleAutoRefresh()");
  assert.equal(f.timers.size, 0);
  let resolve;
  f.context.fetch = () => new Promise((done) => {resolve = done;});
  const pending = f.evaluate("load(null, true)");
  f.element("auto-refresh").checked = false;
  resolve({ok: true, json: async () => ({runs: [{id: "late"}]})});
  await pending;
  assert.equal(f.evaluate("runs.length"), 0);
});

test("history navigation requests filtered pages and resets an empty page", async () => {
  const f = fixture(), requests = [];
  f.element("history-status").value = "failed";
  f.context.fetch = async (url) => {
    requests.push(url);
    const offset = Number(new URLSearchParams(url.split("?")[1]).get("offset") || 0);
    return {ok: true, json: async () => ({runs: offset === 60 ? [] : [{id: String(offset), status: "failed", tasks: []}],
      history_page: {offset, size: 30, has_more: offset === 0}, can_run: false})};
  };
  await f.evaluate("load()");
  assert.equal(f.element("history-next").disabled, false);
  await f.evaluate("changeHistoryPage(30)");
  assert.equal(f.element("history-prev").disabled, false);
  assert.equal(f.element("history-next").disabled, true);
  assert.equal(f.element("history-page").textContent, "Page 2");
  await f.evaluate("changeHistoryPage(60)");
  assert.deepEqual(requests, ["/api/state?status=failed", "/api/state?status=failed&offset=30",
    "/api/state?status=failed&offset=60", "/api/state?status=failed"]);
  assert.equal(f.element("history-prev").disabled, true);
});

test("comparison retains selected runs when browsing another history page", () => {
  const f = fixture();
  f.document.createElement = () => ({value: "", textContent: ""});
  for (const id of ["compare-before", "compare-after"]) {
    const select = f.element(id);
    select.options = [];
    select.append = (option) => select.options.push(option);
    select.replaceChildren = () => { select.options = []; select.value = ""; };
  }
  f.evaluate(`renderCompareChoices = originalCompareChoices;
    runs = [{id: "new", started_at: ""}, {id: "old", started_at: ""}]; renderCompareChoices();`);
  assert.equal(f.element("compare-before").value, "old");
  assert.equal(f.element("compare-after").value, "new");
  f.evaluate(`runs = [{id: "older", started_at: ""}]; renderCompareChoices(true);`);
  assert.deepEqual(f.element("compare-before").options.map((option) => option.value), ["older", "old", "new"]);
  assert.equal(f.element("compare-before").value, "old");
  assert.equal(f.element("compare-after").value, "new");
  f.element("compare-after").value = "older";
  f.evaluate("updateCompareButton()");
  f.evaluate(`runs = []; renderCompareChoices(true);`);
  assert.equal(f.element("compare-before").value, "old");
  assert.equal(f.element("compare-after").value, "older");
  assert.equal(f.element("compare-button").disabled, false);
});

test("language selection translates labels and persists the preference", () => {
  const f = fixture();
  const label = {dataset: {i18n: "Panel de ejecuciones"}, textContent: ""};
  f.document.querySelectorAll = (selector) => selector === "[data-i18n]" ? [label] : [];
  f.evaluate("applyLocale()");
  assert.equal(f.document.documentElement.lang, "en");
  assert.equal(label.textContent, "Run dashboard");
  f.listeners.get("language:change")({target: {value: "es"}});
  assert.equal(f.document.documentElement.lang, "es");
  assert.equal(label.textContent, "Panel de ejecuciones");
  assert.equal(f.storage.get("runledger-language"), "es");
  f.listeners.get("language:change")({target: {value: "en"}});
  assert.equal(label.textContent, "Run dashboard");
  assert.equal(f.evaluate('tr("En caché")'), "Cached");
});

test("all static translation keys have English labels", () => {
  const f = fixture();
  const html = readFileSync(join(__dirname, "../runledger/dashboard_assets/index.html"), "utf8");
  const keys = [...html.matchAll(/data-i18n(?:-aria|-placeholder)?="([^"]+)"/g)].map((match) => match[1]);
  assert.ok(keys.length > 35);
  for (const key of keys) {
    f.context.key = key;
    assert.equal(f.evaluate("typeof translations[key]"), "string", key);
  }
});

test("historical timings show sample counts, cache outcomes and percentiles", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.textContent = "";}
    append(...items) {this.children.push(...items);}
  }
  f.document.createElement = () => new Element();
  const target = f.element("stats-result");
  target.children = [];
  target.append = (...items) => target.children.push(...items);
  f.context.sample = {groups: [{workflow: {file: "flow.json", sha256: "a".repeat(64)}, count: 3, jobs: 2, options: {resume: true, run_timeout: 60},
    task_statuses: {build: "cached"}, wall_seconds: {median: 1, p95: 2},
    critical_path_seconds: {median: 0.5, p95: 1}, tasks: {build: {median: 0.5, p95: 1}}}], skipped: {not_succeeded: 1}};
  f.evaluate("renderStats(sample)");
  const flatten = (node) => [node.textContent, ...(node.children || []).flatMap(flatten)];
  const text = target.children.flatMap(flatten).join(" ");
  assert.match(text, /3 samples · Workers 2 · 1 reused/);
  assert.match(text, /Resume enabled/);
  assert.match(text, /Run time limit 1 min 0 s/);
  assert.match(text, /p95 2.00 s/);
  assert.match(text, /build · Cached/);
  assert.match(text, /Skipped · 1/);
});

test("pinned history filter combines with status and recovers from an invalid index", async () => {
  const f = fixture(), requests = [];
  f.element("history-status").value = "failed";
  f.element("history-pinned").checked = true;
  f.context.fetch = async (url) => {
    requests.push(url);
    return {ok: true, json: async () => ({runs: [], can_run: false, pin_error: true})};
  };
  await f.evaluate("load()");
  assert.deepEqual(requests, ["/api/state?status=failed&pinned=1", "/api/state?status=failed"]);
  assert.equal(f.element("history-pinned").checked, false);
  assert.equal(f.element("history-pinned").disabled, true);
  assert.equal(f.element("pin-warning").hidden, false);
});

test("history renders pin notes as text", () => {
  const f = fixture();
  class Element {
    constructor() {this.children = []; this.attributes = {}; this.dataset = {};}
    append(...items) {this.children.push(...items);}
    replaceChildren(...items) {this.children = items;}
    setAttribute(key, value) {this.attributes[key] = value;}
    addEventListener() {}
  }
  f.document.createElement = () => new Element();
  f.evaluate('locale = "en"; runs = [{id: "abcdef1234", status: "succeeded", started_at: "2026-01-01T00:00:00+00:00", tasks: [], pin: {note: "<release>"}}];');
  const body = f.element("history");
  body.children = [];
  body.append = (...items) => body.children.push(...items);
  f.evaluate("originalHistory(null)");
  const cell = body.children[0].children[0];
  assert.equal(cell.children[1].textContent, "Pinned");
  assert.equal(cell.children[2].textContent, "<release>");
});
