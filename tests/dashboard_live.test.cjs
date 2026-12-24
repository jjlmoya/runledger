const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../runledger/dashboard_assets/dashboard.js"), "utf8");

function fixture() {
  const elements = new Map(), timers = new Map(), calls = [];
  let timerId = 0;
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, {
      checked: false, value: "", textContent: "", dataset: {},
      addEventListener() {}, contains() { return false; }, querySelectorAll() { return []; },
      replaceChildren() {},
    });
    return elements.get(id);
  };
  const document = {getElementById: element, addEventListener() {}, hidden: false, activeElement: null};
  const context = vm.createContext({document, calls, console,
    fetch: () => new Promise(() => {}),
    setTimeout: (callback, delay) => {const id = ++timerId; timers.set(id, {callback, delay}); return id;},
    clearTimeout: (id) => timers.delete(id),
    ResizeObserver: class {observe() {}}, requestAnimationFrame() {},
  });
  const evaluate = (code) => vm.runInContext(code, context);
  evaluate(source);
  evaluate(`render = () => calls.push("render");
    renderMetrics = () => calls.push("metrics"); renderGraph = () => calls.push("graph");
    renderDetail = () => calls.push("detail"); renderHistory = () => calls.push("history");
    renderCompareChoices = () => calls.push("compare"); resetVerification = () => calls.push("verify");
    resetComparison = () => calls.push("resetCompare");`);
  const respond = (runs) => {context.fetch = async () => ({ok: true, json: async () => ({runs, can_run: false})});};
  return {context, document, element, timers, calls, evaluate, respond};
}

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
