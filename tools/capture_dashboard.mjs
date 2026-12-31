// Capture the real demo dashboard with Chrome and Node.js 22 or newer.
import {execFile, spawn} from "node:child_process";
import {copyFile, cp, mkdtemp, mkdir, readFile, rm, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {dirname, join, resolve} from "node:path";
import {fileURLToPath} from "node:url";
import {promisify} from "node:util";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const output = resolve(process.argv[2] || join(root, "docs/screenshots"));
const chrome = process.env.CHROME_BIN || (process.platform === "darwin"
  ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  : process.platform === "win32"
    ? join(process.env.PROGRAMFILES || "C:\\Program Files", "Google", "Chrome", "Application", "chrome.exe")
    : "google-chrome");
const python = process.env.RUNLEDGER_PYTHON || (process.platform === "win32" ? "python" : "python3");
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const execute = promisify(execFile);

async function until(check, description, child) {
  for (let attempt = 0; attempt < 150; attempt++) {
    if (child?.failure) throw child.failure;
    try {
      const value = await check();
      if (value) return value;
    } catch (_) {}
    await sleep(100);
  }
  throw new Error("Timed out waiting for " + description);
}

function launch(command, args) {
  const child = spawn(command, args, {cwd: root, stdio: ["ignore", "pipe", "pipe"]});
  child.on("error", (error) => {child.failure = error;});
  child.on("exit", (code) => {child.failure ||= new Error(command + " exited: " + code);});
  child.stderr.resume();
  return child;
}

async function connect(url) {
  const socket = new WebSocket(url);
  await new Promise((done, fail) => {
    socket.addEventListener("open", done, {once: true});
    socket.addEventListener("error", fail, {once: true});
  });
  let next = 0;
  const pending = new Map();
  socket.addEventListener("message", ({data}) => {
    const message = JSON.parse(data);
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    clearTimeout(request.timer);
    if (message.error) request.fail(new Error(message.error.message));
    else request.done(message.result);
  });
  return {
    close: () => socket.close(),
    send: (method, params = {}) => new Promise((done, fail) => {
      const id = ++next;
      const timer = setTimeout(() => {pending.delete(id); fail(new Error(method + " timed out"));}, 10000);
      pending.set(id, {done, fail, timer});
      socket.send(JSON.stringify({id, method, params}));
    }),
  };
}

const profile = await mkdtemp(join(tmpdir(), "runledger-capture-"));
const performanceProject = await mkdtemp(join(tmpdir(), "runledger-performance-"));
const failureProject = await mkdtemp(join(tmpdir(), "runledger-failure-"));
const catalogProjects = await mkdtemp(join(tmpdir(), "runledger-catalog-"));
const catalogServers = [];
let server, performanceServer, failureServer, browser, client;
try {
  server = launch(python, ["-u", "-m", "runledger", "dashboard", "--no-browser"]);
  let stdout = "";
  server.stdout.on("data", (chunk) => {stdout += chunk;});
  const dashboard = await until(() => {
    return stdout.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
  }, "dashboard", server);
  browser = launch(chrome, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + profile,
    "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "about:blank"]);
  const port = await until(async () => {
    return (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
  }, "Chrome", browser);
  const page = await (await fetch("http://127.0.0.1:" + port + "/json/new?about:blank", {method: "PUT"})).json();
  client = await connect(page.webSocketDebuggerUrl);
  const evaluate = async (expression) => (await client.send("Runtime.evaluate", {
    expression, returnByValue: true, awaitPromise: true,
  })).result.value;
  await client.send("Page.enable");
  await client.send("Emulation.setDeviceMetricsOverride", {width: 1422, height: 1275, deviceScaleFactor: 1, mobile: false});
  await client.send("Page.navigate", {url: dashboard});
  await until(() => evaluate("document.querySelector('#metric-tasks')?.textContent === '4' && !document.querySelector('#critical-path')?.hidden"), "demo data");
  await evaluate("(() => { const filter = document.querySelector('#history-status'); filter.value = 'failed'; filter.dispatchEvent(new Event('change')); })()");
  await until(() => evaluate("document.querySelector('#history .empty')?.textContent.includes('No runs match')"), "history filter");
  await evaluate("document.querySelector('#compare-form').requestSubmit()");
  await until(() => evaluate("document.querySelector('#compare-result .compare-table') !== null"), "cross-page comparison");
  await evaluate("(() => { const filter = document.querySelector('#history-status'); filter.value = ''; filter.dispatchEvent(new Event('change')); })()");
  await until(() => evaluate("document.querySelectorAll('#history .run-link').length === 3"), "unfiltered history");
  await evaluate("document.fonts.ready.then(() => true)");
  await sleep(400);
  const freshDuration = await evaluate("document.querySelector('#metric-time').textContent");
  const capture = async () => (await client.send("Page.captureScreenshot", {format: "jpeg", quality: 90})).data;
  const overview = await capture();
  await client.send("Emulation.setDeviceMetricsOverride", {width: 375, height: 812, deviceScaleFactor: 1, mobile: false});
  await until(() => evaluate("!document.querySelector('#graph-scroll-hint').hidden && document.querySelector('#graph-viewport').tabIndex === 0"), "mobile graph scroll hint");
  await evaluate("document.querySelector('#graph-viewport').focus()");
  await client.send("Input.dispatchKeyEvent", {type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
  await client.send("Input.dispatchKeyEvent", {type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
  await until(() => evaluate("document.querySelector('#graph-viewport').scrollLeft > 0"), "keyboard graph scrolling");
  await evaluate("document.querySelector('#graph-viewport').scrollLeft = 0; document.activeElement.blur()");
  await client.send("Emulation.setDeviceMetricsOverride", {width: 1422, height: 1275, deviceScaleFactor: 1, mobile: false});
  await until(() => evaluate("document.querySelector('#graph-scroll-hint').hidden"), "desktop graph layout");
  await evaluate("document.querySelector('#impact-form').requestSubmit()");
  await until(() => evaluate("document.querySelector('#preview-affected')?.hidden === false"), "change impact");
  await evaluate("document.querySelector('#preview-affected').click()");
  await until(() => evaluate("document.querySelectorAll('#plan-result .plan-row').length === 4"), "affected plan");
  const planBounds = await evaluate(`(() => {
    const r = document.querySelector('#plan-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 10), width: 1422, height: Math.ceil(r.height + 10), scale: 1};
  })()`);
  const affectedPlan = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: planBounds,
  })).data;
  await evaluate("document.querySelector('#impact-paths').dispatchEvent(new Event('input'))");
  await evaluate("document.querySelector('#doctor-button').click()");
  await until(() => evaluate("document.querySelector('#doctor-result')?.textContent.includes('Workflow ready')"), "workflow readiness");
  const doctorBounds = await evaluate(`(() => {
    const r = document.querySelector('#doctor-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const doctor = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: doctorBounds,
  })).data;
  await evaluate("document.querySelector('#repro-button').click()");
  await until(() => evaluate("document.querySelector('#verify-result')?.textContent.includes('Reproducibility')"), "reproducibility check");
  const reproBounds = await evaluate(`(() => {
    const r = document.querySelector('.history-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const reproducibility = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: reproBounds,
  })).data;
  await evaluate("window.scrollTo(0, 0)");
  await evaluate("document.querySelectorAll('#history .run-link')[1].click()");
  await until(() => evaluate("document.querySelector('#metric-cache')?.textContent === '4'"), "cached run");
  await sleep(400);
  const cachedDuration = await evaluate("document.querySelector('#metric-time').textContent");
  const cache = await capture();
  await evaluate("document.querySelectorAll('#history .run-link')[0].click(); document.querySelector('#timeline-button').click()");
  await until(() => evaluate("document.querySelectorAll('.timeline-row').length === 4"), "task timeline");
  await client.send("Emulation.setDeviceMetricsOverride", {width: 1422, height: 900, deviceScaleFactor: 1, mobile: false});
  await sleep(400);
  const timelineBounds = await evaluate(`(() => {
    const r = document.querySelector('.timeline-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const timeline = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: timelineBounds,
  })).data;
  await evaluate("document.querySelector('#estimate-button').click()");
  await until(() => evaluate("document.querySelectorAll('#estimate-result .timeline-row').length === 4"), "schedule estimate");
  await sleep(400);
  const estimateBounds = await evaluate(`(() => {
    const r = document.querySelector('#estimate-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const estimate = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: estimateBounds,
  })).data;
  await evaluate("document.querySelector('#scaling-button').click()");
  await until(() => evaluate("document.querySelectorAll('#estimate-result .timeline-row').length === 16"), "worker comparison");
  await sleep(400);
  const scalingBounds = await evaluate(`(() => {
    const r = document.querySelector('#estimate-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const scaling = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: scalingBounds,
  })).data;
  await evaluate("document.querySelector('#stats-refresh').click()");
  await until(() => evaluate("document.querySelectorAll('.stats-card').length >= 1"), "historical timings");
  await client.send("Emulation.setDeviceMetricsOverride", {width: 1422, height: 900, deviceScaleFactor: 1, mobile: false});
  await evaluate("document.querySelector('.stats-details').open = true");
  await sleep(400);
  const bounds = await evaluate(`(() => {
    const r = document.querySelector('.stats-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const stats = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: bounds,
  })).data;
  const runId = await evaluate("selectedRun");
  await client.send("Page.navigate", {url: dashboard + "/api/report.html?run=" + runId + "&language=en"});
  await until(() => evaluate("document.querySelector('h1')?.textContent === 'Runledger execution report'"), "HTML report");
  await sleep(400);
  const report = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: {x: 0, y: 0, width: 1422, height: 900, scale: 1},
  })).data;
  for (const file of ["workflow.json", "process.py", "sales.csv", "workload.json"]) {
    await copyFile(join(root, "examples/timing-budget", file), join(performanceProject, file));
  }
  const workflow = join(performanceProject, "workflow.json");
  const runPerformance = async () => JSON.parse((await execute(python, ["-m", "runledger", "run", workflow, "--no-cache", "--json"], {cwd: root})).stdout).id;
  const before = await runPerformance();
  await execute(python, ["-m", "runledger", "pin", before, "--root", performanceProject, "--note", "Release baseline"], {cwd: root});
  await writeFile(join(performanceProject, "workload.json"), '{"aggregate_delay_seconds": 0.8}\n');
  const after = await runPerformance();
  performanceServer = launch(python, ["-u", "-m", "runledger", "dashboard", "--root", performanceProject, "--workflow", workflow, "--no-browser"]);
  let performanceOutput = "";
  performanceServer.stdout.on("data", chunk => {performanceOutput += chunk;});
  const performanceUrl = await until(() => performanceOutput.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0], "performance dashboard", performanceServer);
  await client.send("Page.navigate", {url: performanceUrl});
  await until(() => evaluate("document.querySelectorAll('#compare-before option').length === 2"), "performance history");
  await until(() => evaluate("document.querySelector('#plan-button')?.disabled === false"), "plan controls");
  await evaluate("document.querySelector('#plan-button').click()");
  await until(() => evaluate("document.querySelector('#plan-explain-form')?.hidden === false"), "plan baseline selector");
  await evaluate(`document.querySelector('#plan-baseline').value = ${JSON.stringify(before)};
    document.querySelector('#plan-explain-form').requestSubmit()`);
  await until(() => evaluate("document.querySelector('#plan-result')?.textContent.includes('Fingerprint changed')"), "plan explanation");
  await sleep(400);
  const explanationBounds = await evaluate(`(() => {
    const r = document.querySelector('#plan-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const planExplanation = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: explanationBounds,
  })).data;
  await evaluate(`(() => {
    document.querySelector('#compare-before').value = ${JSON.stringify(before)};
    document.querySelector('#compare-after').value = ${JSON.stringify(after)};
    document.querySelector('#compare-after').dispatchEvent(new Event('change'));
    document.querySelector('#compare-form').requestSubmit();
  })()`);
  await until(() => evaluate("document.querySelector('#task-budget-form')?.hidden === false"), "performance comparison");
  await evaluate("document.querySelector('#task-budget-limit').value = '0.3'; document.querySelector('#task-budget-form').requestSubmit()");
  await until(() => evaluate("document.querySelector('#task-budget-result .task-budget-regressed')?.textContent.includes('summarize')"), "task regression");
  await sleep(400);
  const budgetBounds = await evaluate(`(() => {
    const r = document.querySelector('.comparison-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const taskBudget = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: budgetBounds,
  })).data;
  await evaluate("document.querySelector('#history-pinned').click()");
  await until(() => evaluate("document.querySelector('.pin-note')?.textContent === 'Release baseline' && document.querySelectorAll('#history tr[data-run-id]').length === 1"), "pinned history");
  await sleep(400);
  const pinBounds = await evaluate(`(() => {
    const r = document.querySelector('.history-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const pinnedHistory = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: pinBounds,
  })).data;
  for (const file of ["workflow.json", "process.py", "sales.csv", "rules.json"]) {
    await copyFile(join(root, "examples/failure-recovery", file), join(failureProject, file));
  }
  const failureWorkflow = join(failureProject, "workflow.json");
  try {
    await execute(python, ["-m", "runledger", "run", failureWorkflow, "--keep-going", "--json"], {cwd: root});
    throw new Error("Failure example unexpectedly succeeded");
  } catch (error) {
    if (error.code !== 1 || JSON.parse(error.stdout || "{}").status !== "failed") throw error;
  }
  failureServer = launch(python, ["-u", "-m", "runledger", "dashboard", "--root", failureProject,
    "--workflow", failureWorkflow, "--no-browser"]);
  let failureOutput = "";
  failureServer.stdout.on("data", chunk => {failureOutput += chunk;});
  const failureUrl = await until(() => failureOutput.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0], "failure dashboard", failureServer);
  await client.send("Page.navigate", {url: failureUrl});
  await until(() => evaluate("document.querySelector('#diagnose-button')?.disabled === false"), "failed run");
  await evaluate("document.querySelector('#diagnose-button').click()");
  await until(() => evaluate("document.querySelector('#diagnose-result')?.textContent.includes('Recorded causes')"), "failure diagnosis");
  await sleep(400);
  const diagnosisBounds = await evaluate(`(() => {
    const r = document.querySelector('.history-panel').getBoundingClientRect();
    return {x: 0, y: Math.max(0, r.top + scrollY - 16), width: 1422, height: Math.ceil(r.height + 32), scale: 1};
  })()`);
  const diagnosis = (await client.send("Page.captureScreenshot", {
    format: "jpeg", quality: 90, captureBeyondViewport: true, clip: diagnosisBounds,
  })).data;
  for (const [name, target] of [["basic", "report"], ["inventory", "report"], ["monorepo", "deploy"]]) {
    const project = join(catalogProjects, name);
    await cp(join(root, "examples", name), project, {
      recursive: true,
      filter: (source) => ![".runledger", "build", "__pycache__"].includes(source.split(/[\\/]/).at(-1)),
    });
    const workflow = join(project, "workflow.json");
    await execute(python, ["-m", "runledger", "run", workflow, target, "--jobs", "2", "--json"], {cwd: root});
    if (name === "basic") {
      await execute(python, ["-m", "runledger", "run", workflow, target, "--jobs", "2", "--json"], {cwd: root});
    }
    const dashboard = launch(python, ["-u", "-m", "runledger", "dashboard", "--root", project,
      "--workflow", workflow, "--no-browser"]);
    catalogServers.push(dashboard);
    let outputText = "";
    dashboard.stdout.on("data", chunk => {outputText += chunk;});
    const url = await until(() => outputText.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0], name + " dashboard", dashboard);
    await client.send("Page.navigate", {url});
    await until(() => evaluate("document.querySelector('#metric-tasks')?.textContent === '" +
      (name === "monorepo" ? "3" : "2") + "'"), name + " tasks");
    if (name === "basic") {
      await until(() => evaluate("document.querySelector('#metric-cache')?.textContent === '2'"), "cached basic report");
    }
    await sleep(400);
    const screenshot = await capture();
    await mkdir(output, {recursive: true});
    await writeFile(join(output, "catalog-" + name + ".jpg"), Buffer.from(screenshot, "base64"));
  }
  await mkdir(output, {recursive: true});
  await writeFile(join(output, "affected-plan.jpg"), Buffer.from(affectedPlan, "base64"));
  await writeFile(join(output, "plan-explanation.jpg"), Buffer.from(planExplanation, "base64"));
  await writeFile(join(output, "diagnosis.jpg"), Buffer.from(diagnosis, "base64"));
  await writeFile(join(output, "overview.jpg"), Buffer.from(overview, "base64"));
  await writeFile(join(output, "task-budget.jpg"), Buffer.from(taskBudget, "base64"));
  await writeFile(join(output, "pins.jpg"), Buffer.from(pinnedHistory, "base64"));
  await writeFile(join(output, "readiness.jpg"), Buffer.from(doctor, "base64"));
  await writeFile(join(output, "cache.jpg"), Buffer.from(cache, "base64"));
  await writeFile(join(output, "timeline.jpg"), Buffer.from(timeline, "base64"));
  await writeFile(join(output, "estimate.jpg"), Buffer.from(estimate, "base64"));
  await writeFile(join(output, "scaling.jpg"), Buffer.from(scaling, "base64"));
  await writeFile(join(output, "timings.jpg"), Buffer.from(stats, "base64"));
  await writeFile(join(output, "reproducibility.jpg"), Buffer.from(reproducibility, "base64"));
  await writeFile(join(output, "report.jpg"), Buffer.from(report, "base64"));
  console.log("Captured dashboard screenshots in " + output);
  console.log("Demo duration: fresh " + freshDuration + ", cached " + cachedDuration);
} finally {
  client?.close();
  browser?.kill();
  server?.kill("SIGINT");
  performanceServer?.kill("SIGINT");
  failureServer?.kill("SIGINT");
  for (const dashboard of catalogServers) dashboard.kill("SIGINT");
  await sleep(500);
  await rm(profile, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  await rm(performanceProject, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  await rm(failureProject, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  await rm(catalogProjects, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
}
