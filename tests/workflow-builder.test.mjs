import test from "node:test";
import assert from "node:assert/strict";
import {buildWorkflow, exampleTasks, lines, projectFiles, taskFromScript, workflowRunCommands, withTaskInput} from "../website/workflow-builder.mjs";

test("adding a task output connects its producer and rejects conflicting inputs", () => {
  const tasks = exampleTasks();
  tasks[1].inputs = "";
  tasks[1].depends = [];
  const added = withTaskInput(tasks[1], "build/report.md", tasks);
  assert.deepEqual(added, {inputs: "build/report.md", depends: [1], producer: "run"});
  tasks[1].inputs = added.inputs;
  tasks[1].depends = added.depends;
  assert.ok(buildWorkflow(tasks).workflow);
  assert.throws(() => withTaskInput(tasks[1], "BUILD/report.md", tasks), /already listed/);
  assert.throws(() => withTaskInput(tasks[1], "../private.csv", tasks), /valid project-relative/);
  assert.throws(() => withTaskInput(tasks[1], "build/published.md", tasks), /script or output/);
  assert.equal(withTaskInput(tasks[1], "data/other.csv", tasks).producer, null);
});

test("run commands select terminal tasks and safely support all tasks", () => {
  const {workflow} = buildWorkflow(exampleTasks());
  const commands = workflowRunCommands(workflow);
  assert.deepEqual(commands.terminals, ["publish"]);
  assert.equal(commands.target, "publish");
  assert.equal(commands.text, "runledger doctor workflow.json publish\nrunledger run workflow.json publish --explain\nrunledger run workflow.json publish --explain");
  assert.match(workflowRunCommands(workflow, "").text, /^runledger doctor workflow\.json\n/);
  const multiple = {tasks: {report: {}, publish: {depends_on: ["report"]}, audit: {}}};
  assert.deepEqual(workflowRunCommands(multiple).terminals, ["publish", "audit"]);
  assert.equal(workflowRunCommands(multiple).target, "");
  assert.equal(workflowRunCommands(multiple, "audit").target, "audit");
  assert.equal(workflowRunCommands({tasks: {"bad;command": {}}}), null);
  assert.equal(workflowRunCommands(null), null);
});

test("example matches Python script task conventions", () => {
  const {workflow, errors} = buildWorkflow(exampleTasks());
  assert.deepEqual(errors, []);
  assert.deepEqual(workflow.tasks.run, {
    argv: ["{python}", "--", "scripts/report.py"],
    inputs: ["scripts/report.py", "data/sales.csv"], outputs: ["build/report.md"],
    cache: true, python_imports: "scripts/report.py"
  });
  assert.deepEqual(workflow.tasks.publish.depends_on, ["run"]);
});

test("paths, arguments and tasks without outputs", () => {
  const tasks = exampleTasks().slice(0, 1);
  tasks[0].outputs = "";
  tasks[0].args = "--label\r\nHello world\n--verbose";
  const {workflow} = buildWorkflow(tasks);
  assert.deepEqual(workflow.tasks.run.argv.slice(3), ["--label", "Hello world", "--verbose"]);
  assert.equal(workflow.tasks.run.cache, false);
  assert.deepEqual(lines(" a\n\n b "), ["a", "b"]);
});

test("reject unsafe paths and duplicate files", () => {
  for (const path of ["../bad.py", "/bad.py", "C:/bad.py", "a\\b.py", ".runledger/a.py", "a\u200bb.py", "CON.py"]) {
    const tasks = exampleTasks();
    tasks[0].script = path;
    assert.equal(buildWorkflow(tasks).workflow, null, path);
  }
  const tasks = exampleTasks();
  tasks[1].outputs = "build/report.md";
  assert.match(buildWorkflow(tasks).errors.join(), /Multiple tasks/);
  tasks[1].outputs = "build/published.md\nbuild/published.md";
  assert.match(buildWorkflow(tasks).errors.join(), /duplicate/);
});

test("validate dependencies, including transitive input ownership", () => {
  const tasks = exampleTasks();
  tasks[1].depends = [];
  assert.match(buildWorkflow(tasks).errors.join(), /Add a dependency/);
  tasks[1].depends = [1];
  tasks[0].depends = [2];
  assert.match(buildWorkflow(tasks).errors.join(), /cycle/);
  tasks[0].depends = [99];
  assert.match(buildWorkflow(tasks).errors.join(), /removed/);
  tasks[0].depends = [];
  tasks[1].name = "run";
  assert.match(buildWorkflow(tasks).errors.join(), /Duplicate task/);
  tasks[1].name = "publish";
  tasks.push({id: 3, name: "archive", script: "archive.py", inputs: "build/report.md", outputs: "archive.zip", args: "", depends: [2]});
  assert.deepEqual(buildWorkflow(tasks).errors, []);
  assert.equal(buildWorkflow([]).workflow, null);
});

test("folder suggestions use relative names and exclude dependency files", () => {
  const {files, scripts, omitted} = projectFiles([
    "project/scripts/report.py", "project/data/sales.csv", "project/.venv/lib/site.py",
    "project/node_modules/package/index.py", "project/.env", "project/__pycache__/x.pyc",
    "project/scripts/report.py", "project/../outside.py", "bare.py"
  ]);
  assert.deepEqual(files, ["data/sales.csv", "scripts/report.py"]);
  assert.deepEqual(scripts, ["scripts/report.py"]);
  assert.equal(omitted, 0);
  const large = projectFiles(Array.from({length: 5002}, (_, i) => `project/file${i}.py`));
  assert.equal(large.files.length, 5000);
  assert.equal(large.omitted, 2);
});

test("script tasks get portable unique names without guessing outputs", () => {
  const first = taskFromScript(3, "scripts/12 sales-report.py", []);
  assert.equal(first.name, "12_sales-report");
  assert.equal(first.outputs, "");
  const second = taskFromScript(4, "other/12 sales-report.py", [first]);
  assert.equal(second.name, "12_sales-report_2");
  assert.equal(buildWorkflow([first, second]).workflow.tasks[second.name].cache, false);
});

test("import round-trips real workflows and preserves optional fields", async () => {
  const {readFile} = await import("node:fs/promises");
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  for (const name of ["basic", "partitioned-sales", "inventory"]) {
    const source = await readFile(new URL("../examples/" + name + "/workflow.json", import.meta.url), "utf8");
    const {tasks, metadata} = importWorkflow(source);
    assert.deepEqual(buildWorkflow(tasks, metadata).workflow, JSON.parse(source));
  }
  const original = {$schema: "https://example.com/schema.json", tasks: {
    report: {argv: ["{python}", "--", "report.py", "--verbose"], inputs: ["data.csv", "report.py"],
      outputs: ["report.md"], cache: false, python_imports: "report.py"},
    publish: {argv: ["{python}", "publish.py"], inputs: ["publish.py", "report.md"], depends_on: ["report"]}
  }};
  const {tasks, metadata} = importWorkflow(JSON.stringify(original));
  assert.deepEqual(buildWorkflow(tasks, metadata).workflow, original);
  tasks[0].name = "summary";
  tasks[0].script = "summary.py";
  tasks[0].cache = true;
  const edited = buildWorkflow(tasks, metadata).workflow;
  assert.equal(edited.tasks.summary.python_imports, "summary.py");
  assert.equal(edited.tasks.summary.cache, true);
  assert.deepEqual(edited.tasks.publish.depends_on, ["summary"]);
  assert.deepEqual(edited.tasks.summary.argv, ["{python}", "--", "summary.py", "--verbose"]);
});

test("edit input patterns and environment names with dependency checks", async () => {
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  const {matchesPattern, validPattern} = await import("../website/workflow-builder.mjs");
  assert.ok(validPattern("receipts/**/*.csv"));
  for (const path of ["../outside", "/absolute", "a/**b", ".git/file", "C:/file"])
    assert.equal(validPattern(path), false, path);
  assert.ok(matchesPattern("receipts/**/*.csv", "receipts/one.csv"));
  assert.ok(matchesPattern("receipts/**/day-?.[ct]sv", "receipts/2026/day-1.csv"));
  assert.equal(matchesPattern("receipts/*.csv", "receipts/2026/day.csv"), false);
  const original = {tasks: {
    collect: {argv: ["{python}", "collect.py"], inputs: ["collect.py"], outputs: ["build/one.csv"]},
    report: {argv: ["{python}", "report.py"], inputs: ["report.py"], depends_on: ["collect"],
      input_globs: ["build/**/*.csv"], input_excludes: ["build/drafts/**"], require_input_globs: true,
      pass_env: ["WAREHOUSE_ID"]}
  }};
  const {tasks, metadata} = importWorkflow(JSON.stringify(original));
  assert.deepEqual(buildWorkflow(tasks, metadata).workflow, original);
  tasks[1].passEnv = "WAREHOUSE_ID\nREGION";
  assert.deepEqual(buildWorkflow(tasks, metadata).workflow.tasks.report.pass_env, ["WAREHOUSE_ID", "REGION"]);
  tasks[1].depends = [];
  assert.match(buildWorkflow(tasks, metadata).errors.join(), /Add a dependency on collect/);
  tasks[1].inputExcludes = "build/**";
  assert.ok(buildWorkflow(tasks, metadata).workflow);
  tasks[1].passEnv = "TOKEN\ntoken";
  assert.equal(buildWorkflow(tasks, metadata).workflow, null);
});

test("import rejects unsupported or invalid workflows without rewriting them", async () => {
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  const task = {argv: ["{python}", "run.py"], inputs: ["run.py"]};
  for (const source of ["{", "null", JSON.stringify({tasks: {run: {...task, env: {TOKEN: "secret"}}}}),
    JSON.stringify({tasks: {run: {...task, outputs: null}}}),
    JSON.stringify({tasks: {run: {...task, argv: ["python", "run.py"]}}}),
    JSON.stringify({tasks: {run: {...task, depends_on: ["missing"]}}}),
    JSON.stringify({tasks: {run: {...task, argv: ["{python}", "run.py", " space "]}}})]) {
    assert.throws(() => importWorkflow(source));
  }
});

test("build and import modules in root and src layouts", async () => {
  const {exampleModuleTasks, moduleLayout} = await import("../website/workflow-builder.mjs");
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  assert.equal(moduleLayout("pkg", "src/pkg/__main__.py"), "src/");
  assert.equal(moduleLayout("pkg.report", "pkg/report.py"), "");
  assert.equal(moduleLayout("pkg.report", "other/report.py"), null);
  assert.equal(moduleLayout("ventas.informe_ñ", "src/ventas/informe_ñ.py"), "src/");
  const original = buildWorkflow(exampleModuleTasks()).workflow;
  assert.deepEqual(original.tasks.run.argv, ["{python}", "-m", "sales_pipeline.report"]);
  assert.deepEqual(original.tasks.run.env, {PYTHONPATH: "src"});
  const imported = importWorkflow(JSON.stringify(original));
  assert.deepEqual(buildWorkflow(imported.tasks, imported.metadata).workflow, original);
  imported.tasks[0].kind = "script";
  const changed = buildWorkflow(imported.tasks, imported.metadata).workflow.tasks.run;
  assert.equal("env" in changed, false);
  assert.deepEqual(changed.argv, ["{python}", "src/sales_pipeline/report.py"]);
  const ambiguous = buildWorkflow(exampleModuleTasks(), {}, [
    "sales_pipeline/report.py", "src/sales_pipeline/report.py"
  ]);
  assert.match(ambiguous.errors.join(), /multiple module sources/);
  original.tasks.run.env.EXTRA = "value";
  assert.throws(() => importWorkflow(JSON.stringify(original)), /environment/);
});

test("module source must match the dotted name", async () => {
  const {exampleModuleTasks} = await import("../website/workflow-builder.mjs");
  const tasks = exampleModuleTasks();
  tasks[0].script = "src/other/report.py";
  assert.equal(buildWorkflow(tasks).workflow, null);
  tasks[0].module = "other.report";
  assert.ok(buildWorkflow(tasks).workflow);
});

test("edit execution limits and preserve imported retry codes and resources", async () => {
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  const original = {tasks: {report: {
    argv: ["{python}", "report.py"], inputs: ["report.py"], outputs: ["report.md"], cache: true,
    timeout: 20, total_timeout: 60, retries: 2, retry_delay: 0.5, retry_codes: [1, 5], resources: ["warehouse"]
  }}};
  const {tasks, metadata} = importWorkflow(JSON.stringify(original));
  assert.deepEqual(buildWorkflow(tasks, metadata).workflow, original);
  tasks[0].timeout = "30.5";
  tasks[0].retries = "3";
  tasks[0].total_timeout = "";
  const result = buildWorkflow(tasks, metadata).workflow.tasks.report;
  assert.equal(result.timeout, 30.5);
  assert.equal(result.retries, 3);
  assert.equal("total_timeout" in result, false);
  assert.deepEqual(result.retry_codes, [1, 5]);
  assert.deepEqual(result.resources, ["warehouse"]);
});

test("reject invalid execution settings on import and in the form", async () => {
  const {importWorkflow} = await import("../website/workflow-import.mjs");
  const base = {argv: ["{python}", "report.py"], inputs: ["report.py"]};
  for (const options of [{timeout: 0}, {total_timeout: -1}, {retries: 11}, {retries: 1.5},
    {retry_delay: 3601}, {retry_codes: [0]}, {retry_codes: [1, 1]}, {resources: ["bad name"]},
    {resources: ["db", "db"]}]) {
    assert.throws(() => importWorkflow(JSON.stringify({tasks: {report: {...base, ...options}}})));
  }
  for (const [field, value] of [["timeout", "0"], ["total_timeout", "-1"], ["retries", "1.5"],
    ["retries", "11"], ["retry_delay", "3601"], ["timeout", "Infinity"], ["timeout", "0x10"]]) {
    const tasks = exampleTasks();
    tasks[0][field] = value;
    assert.equal(buildWorkflow(tasks).workflow, null, field + "=" + value);
  }
  const tasks = exampleTasks();
  Object.assign(tasks[0], {timeout: "0.5", total_timeout: "10", retries: "0", retry_delay: "0"});
  assert.deepEqual(Object.fromEntries(["timeout", "total_timeout", "retries", "retry_delay"]
    .map(field => [field, buildWorkflow(tasks).workflow.tasks.run[field]])),
  {timeout: 0.5, total_timeout: 10, retries: 0, retry_delay: 0});
});
