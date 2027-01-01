import {buildWorkflow, exampleTasks, projectFiles, taskFromScript, workflowRunCommands, withTaskInput} from "./workflow-builder.mjs";

import {importWorkflow} from "./workflow-import.mjs";

let tasks = exampleTasks(), nextId = 3, availableFiles = [], metadata = {};
const forms = document.querySelector("#task-forms");
const download = document.querySelector("#download");
const preview = document.querySelector("#preview");
const validation = document.querySelector("#validation");
const errorsList = document.querySelector("#errors");
const runTarget = document.querySelector("#run-target");
const runCommands = document.querySelector("#run-commands");
const copyCommands = document.querySelector("#copy-commands");
const copyStatus = document.querySelector("#copy-status");
let selectedTarget = null;
let suggestionKey = "";
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
};

function update() {
  const result = buildWorkflow(tasks, metadata, availableFiles);
  const suggestions = new Set([...availableFiles, ...tasks.flatMap(task => task.outputs.split(/\r?\n/).map(path => path.trim()).filter(Boolean))]);
  const key = JSON.stringify([...suggestions]);
  if (key !== suggestionKey) {
    suggestionKey = key;
    document.querySelector("#project-files").replaceChildren(...[...suggestions].map(path => {
      const option = element("option");
      option.value = path;
      return option;
    }));
  }
  validation.textContent = result.errors.length ? "Fix the following fields before downloading." : "Workflow is ready to download.";
  errorsList.replaceChildren(...result.errors.map(error => element("li", error)));
  preview.textContent = result.workflow ? JSON.stringify(result.workflow, null, 2) : "Complete the fields above to preview your workflow.";
  download.disabled = !result.workflow;
  const commands = workflowRunCommands(result.workflow, selectedTarget);
  const text = commands?.text || "Complete the workflow above to see commands.";
  if (runCommands.textContent !== text) copyStatus.textContent = "";
  runCommands.textContent = text;
  runTarget.replaceChildren();
  for (const [value, label] of [["", "All tasks"], ...(commands?.terminals || []).map(name => [name, name])]) {
    const option = element("option", label);
    option.value = value;
    runTarget.append(option);
  }
  runTarget.value = commands?.target || "";
  runTarget.disabled = !commands;
  copyCommands.disabled = !commands;
}

runTarget.addEventListener("change", () => { selectedTarget = runTarget.value; update(); });
copyCommands.addEventListener("click", async () => {
  try {
    if (!navigator.clipboard) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(runCommands.textContent);
    copyStatus.textContent = "Commands copied.";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(runCommands);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copyStatus.textContent = "Commands selected. Use your keyboard to copy them.";
  }
});

function dependencies() {
  for (const task of tasks) {
    const group = document.querySelector(`#dependencies-${task.id}`);
    group.replaceChildren();
    const others = tasks.filter(other => other.id !== task.id);
    if (!others.length) group.append(element("p", "No other tasks yet.", "event-description"));
    for (const other of others) {
      const label = element("label", undefined, "builder-check");
      const check = element("input");
      check.type = "checkbox";
      check.checked = task.depends.includes(other.id);
      check.addEventListener("change", () => {
        task.depends = check.checked ? [...task.depends, other.id] : task.depends.filter(id => id !== other.id);
        update();
      });
      label.append(check, document.createTextNode(other.name.trim() || `Task ${other.id}`));
      group.append(label);
    }
  }
}

function render() {
  forms.replaceChildren();
  for (const task of tasks) {
    const card = element("fieldset", undefined, "builder-card");
    card.append(element("legend", `Task ${task.id}`));
    const grid = element("div", undefined, "builder-fields");
    const kindLabel = element("label", "Run as");
    const kind = element("select");
    kind.className = "builder-kind";
    for (const [value, title] of [["script", "Python script"], ["module", "Python module"]]) {
      const option = element("option", title);
      option.value = value;
      kind.append(option);
    }
    kind.value = task.kind || "script";
    kindLabel.append(kind);
    grid.append(kindLabel);
    const moduleLabel = element("label", "Dotted module name");
    const moduleInput = element("input");
    moduleInput.type = "text";
    moduleInput.placeholder = "sales_pipeline.report";
    moduleInput.value = task.module || "";
    moduleInput.addEventListener("input", () => { task.module = moduleInput.value; update(); });
    moduleLabel.append(moduleInput);
    moduleLabel.hidden = kind.value !== "module";
    grid.append(moduleLabel);
    let sourceLabel;
    kind.addEventListener("change", () => {
      task.kind = kind.value;
      moduleLabel.hidden = kind.value !== "module";
      sourceLabel.firstChild.textContent = kind.value === "module" ? "Module source file" : "Python script";
      update();
    });
    for (const [key, title, placeholder, multiline] of [
      ["name", "Task name", "report", false],
      ["script", kind.value === "module" ? "Module source file" : "Python script", "scripts/report.py", false],
      ["inputs", "Input files · one per line", "data/sales.csv", true],
      ["outputs", "Output files · one per line", "build/report.md", true],
      ["args", "Script arguments · one per line", "--verbose", true]
    ]) {
      const label = element("label", title);
      if (key === "script") sourceLabel = label;
      const input = element(multiline ? "textarea" : "input");
      if (multiline) input.rows = 2;
      else input.type = "text";
      input.value = task[key];
      input.placeholder = placeholder;
      if (key === "script" && availableFiles.length) input.setAttribute("list", "project-files");
      input.addEventListener("input", () => {
        task[key] = input.value;
        if (key === "name") dependencies();
        if (key === "outputs") {
          const check = card.querySelector(".builder-cache");
          check.disabled = !input.value.trim();
          check.checked = !check.disabled && task.cache !== false;
        }
        update();
      });
      label.append(input);
      grid.append(label);
    }
    const taskOptions = element("div", undefined, "builder-task-options");
    for (const [key, title] of [["cache", "Reuse verified outputs"], ["trackImports", "Track local Python imports"]]) {
      const label = element("label", undefined, "builder-check");
      const check = element("input");
      check.type = "checkbox";
      check.checked = task[key] !== false;
      if (key === "cache") {
        check.className = "builder-cache";
        check.disabled = !task.outputs.trim();
        check.checked = !check.disabled && task.cache !== false;
      }
      check.addEventListener("change", () => { task[key] = check.checked; update(); });
      label.append(check, document.createTextNode(title));
      taskOptions.append(label);
    }
    grid.append(taskOptions);
    const inputOptions = element("details", undefined, "builder-input-options");
    inputOptions.append(element("summary", "Input patterns and environment"));
    for (const [key, title, placeholder] of [
      ["inputGlobs", "Input patterns · one per line", "receipts/**/*.csv"],
      ["inputExcludes", "Exclude patterns · one per line", "receipts/drafts/**"],
      ["passEnv", "Required environment variable names · one per line", "WAREHOUSE_ID"]
    ]) {
      const label = element("label", title);
      const input = element("textarea");
      input.rows = 2;
      input.value = task[key] || "";
      input.placeholder = placeholder;
      input.addEventListener("input", () => { task[key] = input.value; update(); });
      label.append(input);
      inputOptions.append(label);
    }
    const requiredLabel = element("label", undefined, "builder-check");
    const required = element("input");
    required.type = "checkbox";
    required.checked = !!task.requireInputGlobs;
    required.addEventListener("change", () => { task.requireInputGlobs = required.checked; update(); });
    requiredLabel.append(required, document.createTextNode("Require a match for every input pattern"));
    inputOptions.append(requiredLabel, element("p", "Only variable names are saved. Set their values in the environment when running the workflow.", "event-description"));
    grid.append(inputOptions);
    const execution = element("details", undefined, "builder-execution");
    execution.append(element("summary", "Timeouts and retries"));
    for (const [key, title, placeholder] of [
      ["timeout", "Task timeout · seconds", "No limit"],
      ["total_timeout", "Total timeout including retries · seconds", "No limit"],
      ["retries", "Retry attempts", "0"],
      ["retry_delay", "Delay between retries · seconds", "0"]
    ]) {
      const label = element("label", title);
      const input = element("input");
      input.type = "text";
      input.inputMode = "decimal";
      input.value = task[key] ?? "";
      input.placeholder = placeholder;
      input.addEventListener("input", () => { task[key] = input.value; update(); });
      label.append(input);
      execution.append(label);
    }
    const preserved = ["retry_codes", "resources"].filter(key => key in (task.original || {}));
    if (preserved.length) execution.append(element("p",
      "Imported settings preserved in the download · " + preserved.join(", ") + ". Edit these with the CLI.",
      "event-description"));
    grid.append(execution);
    {
      const picker = element("div", undefined, "builder-file-picker");
      const label = element("label", "Add a project file or task output");
      const input = element("input");
      input.type = "text";
      input.setAttribute("list", "project-files");
      input.placeholder = "Search file paths";
      label.append(input);
      const add = element("button", "Add input", "button secondary");
      add.type = "button";
      const status = element("p", "", "event-description");
      status.setAttribute("role", "status");
      add.addEventListener("click", () => {
        try {
          const result = withTaskInput(task, input.value, tasks);
          task.inputs = card.querySelectorAll("textarea")[0].value = result.inputs;
          task.depends = result.depends;
          input.value = "";
          status.textContent = result.producer ? "Dependency added on " + result.producer + "." : "Input added.";
          dependencies();
          update();
        } catch (error) {
          status.textContent = error.message;
        }
      });
      picker.append(label, add, status);
      grid.append(picker);
    }
    const deps = element("fieldset", undefined, "builder-dependencies");
    deps.append(element("legend", "Wait for these tasks"));
    const options = element("div");
    options.id = `dependencies-${task.id}`;
    deps.append(options);
    grid.append(deps);
    card.append(grid);
    const remove = element("button", "Remove task", "button secondary");
    remove.type = "button";
    remove.disabled = tasks.length === 1;
    remove.addEventListener("click", () => {
      tasks = tasks.filter(other => other.id !== task.id);
      for (const other of tasks) other.depends = other.depends.filter(id => id !== task.id);
      render();
    });
    card.append(remove);
    forms.append(card);
  }
  dependencies();
  update();
}

const folder = document.querySelector("#project-folder");
const scriptSelect = document.querySelector("#folder-scripts");
const addScript = document.querySelector("#add-script");
folder.addEventListener("change", () => {
  const selection = projectFiles(Array.from(folder.files, file => file.webkitRelativePath));
  availableFiles = selection.files;
  scriptSelect.replaceChildren(...selection.scripts.map(path => {
    const option = element("option", path);
    option.value = path;
    return option;
  }));
  document.querySelector(".builder-folder-actions").hidden = !selection.scripts.length;
  addScript.disabled = !selection.scripts.length;
  document.querySelector("#folder-status").textContent = folder.files.length
    ? `${availableFiles.length} suggested files · ${selection.scripts.length} Python scripts.` +
      (selection.omitted ? ` ${selection.omitted} additional files omitted from suggestions.` : "")
    : "No folder selected.";
  render();
});
addScript.addEventListener("click", () => {
  if (!scriptSelect.value) return;
  tasks.push(taskFromScript(nextId++, scriptSelect.value, tasks));
  render();
  forms.lastElementChild.querySelector("input").focus();
});
const importer = document.querySelector("#import-workflow");
let importAttempt = 0;
importer.addEventListener("change", async () => {
  const attempt = ++importAttempt, file = importer.files[0];
  if (!file) return;
  const status = document.querySelector("#import-status");
  try {
    if (file.size > 1_000_000) throw new Error("Workflow files must be smaller than 1 MB.");
    const source = await file.text();
    if (attempt !== importAttempt) return;
    const imported = importWorkflow(source);
    tasks = imported.tasks;
    metadata = imported.metadata;
    nextId = tasks.length + 1;
    render();
    status.textContent = "Imported " + tasks.length + (tasks.length === 1 ? " task" : " tasks") + " from " + file.name +
      ". Review timeouts and retries in each task before downloading.";
  } catch (error) {
    if (attempt === importAttempt) status.textContent = `Import failed. ${error.message} Your current form is unchanged.`;
  } finally {
    if (attempt === importAttempt) importer.value = "";
  }
});

document.querySelector("#blank").addEventListener("click", () => {
  tasks = [];
  metadata = {};
  render();
});

document.querySelector("#add-task").addEventListener("click", () => {
  const id = nextId++;
  tasks.push({id, name: `task${id}`, script: "", inputs: "", outputs: "", args: "", depends: []});
  render();
  forms.lastElementChild.querySelector("input").focus();
});
document.querySelector("#reset").addEventListener("click", () => {
  tasks = exampleTasks();
  metadata = {};
  nextId = 3;
  render();
});
download.addEventListener("click", () => {
  const {workflow} = buildWorkflow(tasks, metadata, availableFiles);
  if (!workflow) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(workflow, null, 2) + "\n"], {type: "application/json"}));
  const link = element("a");
  link.href = url;
  link.download = "workflow.json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
render();
