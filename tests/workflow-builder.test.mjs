import test from "node:test";
import assert from "node:assert/strict";
import {buildWorkflow, exampleTasks, lines, projectFiles, taskFromScript} from "../website/workflow-builder.mjs";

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
