// Verify the built impact demo in Chrome. Requires Node.js 22+ and Chrome.
import {createServer} from "node:http";
import {mkdtemp, readFile, rm, writeFile} from "node:fs/promises";
import {spawn} from "node:child_process";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import assert from "node:assert/strict";

if (!process.argv[2]) throw new Error("Usage: node tools/check_impact_demo.mjs BUILT_SITE");
const root = resolve(process.argv[2]);
const mime = {html: "text/html", mjs: "text/javascript", css: "text/css", json: "application/json"};
const server = createServer(async (request, response) => {
  const name = request.url.slice(1);
  try {
    if (!["impact-demo.html", "impact-demo.mjs", "impact-demo.json", "styles.css"].includes(name)) throw new Error();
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
  await send("Page.navigate", {url: `http://127.0.0.1:${server.address().port}/impact-demo.html`});
  await until("document.querySelector('#report-content')?.textContent.includes('Pen')");
  if (process.env.RUNLEDGER_IMPACT_SCREENSHOT) {
    const screenshot = await send("Page.captureScreenshot", {format: "jpeg", quality: 90});
    await writeFile(process.env.RUNLEDGER_IMPACT_SCREENSHOT, Buffer.from(screenshot.data, "base64"));
  }
  await evaluate("document.querySelector('input[value=publisher]').click()");
  await until("document.querySelector('#report-content').textContent.includes('Reviewed for publication')");
  assert.equal(await evaluate("document.querySelectorAll('#impact-tasks .status-pill')[0].textContent"), "Reused");
  await evaluate("document.querySelector('input[value=invalid]').click()");
  await until("document.querySelector('#report-content').textContent.includes('No new report')");
  assert.equal(await evaluate("document.querySelectorAll('#impact-tasks .status-pill')[1].textContent"), "Skipped");
  await evaluate("document.querySelector('#before').click()");
  await until("document.querySelector('#report-content').textContent.includes('Notebook')");
  assert.equal(await evaluate("document.querySelector('#before').getAttribute('aria-pressed')"), "true");
  await send("Emulation.setDeviceMetricsOverride", {width: 375, height: 812, deviceScaleFactor: 1, mobile: false});
  assert.ok(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile layout overflows");
  console.log("Impact demo verified in Chrome");
} finally {
  socket?.close();
  browser.kill();
  server.close();
  await sleep(300);
  await rm(profile, {recursive: true, force: true}).catch(() => {});
}
