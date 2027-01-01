// Verify the built workflow builder in Chrome. Requires Node.js 22+ and Chrome.
import {createServer} from "node:http";
import {mkdir, mkdtemp, readFile, rm, writeFile} from "node:fs/promises";
import {spawn} from "node:child_process";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import assert from "node:assert/strict";

if (!process.argv[2]) throw new Error("Usage: node tools/check_workflow_builder.mjs BUILT_SITE");
const root = resolve(process.argv[2]);
const mime = {html: "text/html", mjs: "text/javascript", css: "text/css", json: "application/json"};
const server = createServer(async (request, response) => {
  const name = request.url.slice(1);
  try {
    if (!["workflow-builder.html", "workflow-builder.mjs", "workflow-builder-ui.mjs", "workflow-import.mjs", "styles.css"].includes(name)) throw new Error();
    const data = await readFile(join(root, name));
    response.writeHead(200, {"Content-Type": mime[name.split(".").at(-1)]});
    response.end(data);
  } catch {
    response.writeHead(404);
    response.end();
  }
});
await new Promise(done => server.listen(0, "127.0.0.1", done));
const profile = await mkdtemp(join(tmpdir(), "runledger-chrome-"));
const chrome = process.env.CHROME_BIN || (process.platform === "darwin"
  ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "google-chrome");
const browser = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + profile,
  "--no-first-run", "--no-default-browser-check", "--disable-dev-shm-usage", "about:blank"],
  {stdio: ["ignore", "ignore", "pipe"]});
let browserError, socket, browserLog = "";
browser.stderr.setEncoding("utf8");
browser.stderr.on("data", chunk => { browserLog = (browserLog + chunk).slice(-8000); });
browser.on("error", error => { browserError = error; });
browser.on("exit", code => { browserError ||= new Error(`Chrome exited: ${code}`); });
const sleep = ms => new Promise(done => setTimeout(done, ms));
try {
  let port;
  for (let attempt = 0; attempt < 600 && !port; attempt++) {
    if (browserError) throw browserError;
    try { port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; } catch {}
    if (!port) await sleep(100);
  }
  assert.ok(port, `Chrome did not start within 60 seconds. stderr: ${browserLog}`);
  const page = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, {method: "PUT"})).json();
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  let sequence = 0;
  const pending = new Map();
  socket.onmessage = ({data}) => {
    const message = JSON.parse(data), request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    clearTimeout(request.timer);
    if (message.error) request.fail(new Error(message.error.message));
    else request.done(message.result);
  };
  const send = (method, params = {}) => new Promise((done, fail) => {
    const id = ++sequence;
    const timer = setTimeout(() => { pending.delete(id); fail(new Error(`${method} timed out`)); }, 10000);
    pending.set(id, {done, fail, timer});
    socket.send(JSON.stringify({id, method, params}));
  });
  const evaluate = async expression => (await send("Runtime.evaluate", {expression, returnByValue: true})).result.value;
  const until = async expression => {
    for (let attempt = 0; attempt < 150; attempt++) {
      if (await evaluate(expression)) return;
      await sleep(100);
    }
    throw new Error("Timed out: " + expression);
  };
  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", {width: 1200, height: 1000, deviceScaleFactor: 1, mobile: false});

  const downloads = join(profile, "downloads");
  await mkdir(downloads);
  await send("Browser.setDownloadBehavior", {behavior: "allow", downloadPath: downloads});
  await send("Page.navigate", {url: `http://127.0.0.1:${server.address().port}/workflow-builder.html`});
  await until("document.querySelector('#validation')?.textContent.includes('ready')");
  const preview = async () => JSON.parse(await evaluate("document.querySelector('#preview').textContent"));
  assert.deepEqual((await preview()).tasks.publish.depends_on, ["run"]);
  await evaluate(`(() => {
    const card = document.querySelectorAll('.builder-card')[1];
    const input = card.querySelector('textarea');
    input.value = ''; input.dispatchEvent(new Event('input'));
    document.querySelector('#dependencies-2 input').click();
    const picker = card.querySelector('.builder-file-picker');
    picker.querySelector('input').value = 'build/report.md';
    picker.querySelector('button').click();
  })()`);
  assert.deepEqual((await preview()).tasks.publish.depends_on, ["run"]);
  assert.deepEqual((await preview()).tasks.publish.inputs, ["scripts/publish.py", "build/report.md"]);
  assert.equal(await evaluate("document.querySelector('#run-target').value"), "publish");
  assert.match(await evaluate("document.querySelector('#run-commands').textContent"), /runledger run workflow\.json publish --explain/);
  await evaluate("document.querySelector('#run-target').value = ''; document.querySelector('#run-target').dispatchEvent(new Event('change'))");
  assert.match(await evaluate("document.querySelector('#run-commands').textContent"), /^runledger doctor workflow\.json\n/);
  await evaluate("document.querySelector('#run-target').value = 'publish'; document.querySelector('#run-target').dispatchEvent(new Event('change'))");
  await evaluate("Object.defineProperty(navigator, 'clipboard', {value: undefined, configurable: true}); document.querySelector('#copy-commands').click()");
  await until("document.querySelector('#copy-status').textContent.includes('selected')");
  assert.match(await evaluate("window.getSelection().toString()"), /runledger run workflow\.json publish/);
  await evaluate("window.getSelection().removeAllRanges()");
  await evaluate("document.querySelector('#dependencies-2 input').click()");
  await until("document.querySelector('#errors').textContent.includes('Add a dependency')");
  assert.equal(await evaluate("document.querySelector('#download').disabled"), true);
  await evaluate("document.querySelector('#dependencies-2 input').click()");
  await until("!document.querySelector('#download').disabled");
  await evaluate("document.querySelector('#add-task').click()");
  await until("document.querySelectorAll('.builder-card').length === 3");
  assert.equal(await evaluate("document.querySelector('#download').disabled"), true);
  await evaluate("document.querySelectorAll('.builder-card')[2].querySelector('button').click()");
  await evaluate("document.querySelector('#reset').click()");
  await until("!document.querySelector('#download').disabled");
  await evaluate("document.querySelector('#download').click()");
  let downloaded;
  for (let attempt = 0; attempt < 150 && !downloaded; attempt++) {
    try { downloaded = JSON.parse(await readFile(join(downloads, "workflow.json"), "utf8")); } catch {}
    if (!downloaded) await sleep(100);
  }
  assert.deepEqual(downloaded, await preview());
  const project = join(profile, "sample-project");
  await mkdir(join(project, "scripts"), {recursive: true});
  await mkdir(join(project, "data"));
  await mkdir(join(project, ".venv"));
  await writeFile(join(project, "scripts", "report.py"), "print('report')");
  await writeFile(join(project, "data", "sales.csv"), "name,quantity\nPen,2\n");
  await writeFile(join(project, ".venv", "hidden.py"), "");
  const document = await send("DOM.getDocument");
  const field = await send("DOM.querySelector", {nodeId: document.root.nodeId, selector: "#project-folder"});
  await send("DOM.setFileInputFiles", {nodeId: field.nodeId, files: [project]});
  await until("document.querySelector('#folder-status').textContent.includes('1 Python scripts')");
  assert.equal(await evaluate("document.querySelector('#folder-scripts').value"), "scripts/report.py");
  await evaluate("document.querySelector('#blank').click(); document.querySelector('#add-script').click()");
  await until("document.querySelectorAll('.builder-card').length === 1");
  await evaluate("document.querySelector('.builder-file-picker input').value = 'data/sales.csv'; document.querySelector('.builder-file-picker button').click()");
  assert.deepEqual((await preview()).tasks.report.inputs, ["scripts/report.py", "data/sales.csv"]);
  assert.equal((await preview()).tasks.report.cache, false);
  const importField = await send("DOM.querySelector", {nodeId: document.root.nodeId, selector: "#import-workflow"});
  const bad = join(profile, "advanced.json");
  await writeFile(bad, JSON.stringify({tasks: {report: {argv: ["{python}", "report.py"], inputs: ["report.py"], timeout: 0}}}));
  await send("DOM.setFileInputFiles", {nodeId: importField.nodeId, files: [bad]});
  await until("document.querySelector('#import-status').textContent.includes('Import failed')");
  assert.deepEqual((await preview()).tasks.report.inputs, ["scripts/report.py", "data/sales.csv"]);
  const good = join(profile, "workflow.json");
  const original = {$schema: "https://example.com/schema.json", tasks: {
    report: {argv: ["{python}", "report.py"], inputs: ["report.py", "sales.csv"], outputs: ["report.md"], cache: false,
      timeout: 5, retries: 2, retry_delay: 0.5, retry_codes: [1], resources: ["warehouse"]}
  }};
  await writeFile(good, JSON.stringify(original));
  await send("DOM.setFileInputFiles", {nodeId: importField.nodeId, files: [good]});
  await until("document.querySelector('#import-status').textContent.includes('Imported 1 task')");
  assert.deepEqual(await preview(), original);
  await evaluate("const field = document.querySelectorAll('.builder-card input[type=text]')[1]; field.value = 'summary'; field.dispatchEvent(new Event('input', {bubbles:true}))");
  assert.deepEqual((await preview()).tasks.summary, original.tasks.report);
  await evaluate("const card = document.querySelector('.builder-card'); const kind = card.querySelector('.builder-kind'); kind.value = 'module'; kind.dispatchEvent(new Event('change', {bubbles:true})); const fields = card.querySelectorAll('input[type=text]'); fields[0].value = 'sales_pipeline.report'; fields[0].dispatchEvent(new Event('input', {bubbles:true})); fields[2].value = 'src/sales_pipeline/report.py'; fields[2].dispatchEvent(new Event('input', {bubbles:true}))");
  assert.deepEqual((await preview()).tasks.summary.argv, ["{python}", "-m", "sales_pipeline.report"]);
  assert.deepEqual((await preview()).tasks.summary.env, {PYTHONPATH: "src"});
  await evaluate("document.querySelector('.builder-execution summary').click(); { const limit = document.querySelector('.builder-execution input'); limit.value = '0'; limit.dispatchEvent(new Event('input', {bubbles:true})); }");
  await until("document.querySelector('#download').disabled");
  await evaluate("{ const limit = document.querySelector('.builder-execution input'); limit.value = '15'; limit.dispatchEvent(new Event('input', {bubbles:true})); }");
  await until("!document.querySelector('#download').disabled");
  const updated = (await preview()).tasks.summary;
  assert.equal(updated.timeout, 15);
  assert.equal(updated.retries, 2);
  assert.deepEqual(updated.retry_codes, [1]);
  assert.deepEqual(updated.resources, ["warehouse"]);
  await evaluate("document.querySelector('.builder-input-options summary').click(); { const fields = document.querySelectorAll('.builder-input-options textarea'); fields[0].value = 'receipts/**/*.csv'; fields[0].dispatchEvent(new Event('input', {bubbles:true})); fields[1].value = 'receipts/drafts/**'; fields[1].dispatchEvent(new Event('input', {bubbles:true})); fields[2].value = 'WAREHOUSE_ID'; fields[2].dispatchEvent(new Event('input', {bubbles:true})); }");
  await evaluate("document.querySelector('.builder-input-options input[type=checkbox]').click()");
  const withInputs = (await preview()).tasks.summary;
  assert.deepEqual(withInputs.input_globs, ["receipts/**/*.csv"]);
  assert.deepEqual(withInputs.input_excludes, ["receipts/drafts/**"]);
  assert.deepEqual(withInputs.pass_env, ["WAREHOUSE_ID"]);
  assert.equal(withInputs.require_input_globs, true);


  await send("Emulation.setDeviceMetricsOverride", {width: 375, height: 812, deviceScaleFactor: 1, mobile: false});
  assert.ok(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile layout overflows");
  console.log("Workflow builder and download verified in Chrome");
} finally {
  socket?.close();
  browser.kill();
  server.close();
  await sleep(300);
  await rm(profile, {recursive: true, force: true}).catch(() => {});
}
