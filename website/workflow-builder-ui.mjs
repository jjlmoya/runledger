import {buildWorkflow, exampleTasks, projectFiles, taskFromScript} from "./workflow-builder.mjs";

let tasks = exampleTasks(), nextId = 3, availableFiles = [];
const forms = document.querySelector("#task-forms");
const download = document.querySelector("#download");
const preview = document.querySelector("#preview");
const validation = document.querySelector("#validation");
const errorsList = document.querySelector("#errors");
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
};

function update() {
  const result = buildWorkflow(tasks);
  validation.textContent = result.errors.length ? "Fix the following fields before downloading." : "Workflow is ready to download.";
  errorsList.replaceChildren(...result.errors.map(error => element("li", error)));
  preview.textContent = result.workflow ? JSON.stringify(result.workflow, null, 2) : "Complete the fields above to preview your workflow.";
  download.disabled = !result.workflow;
}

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
    for (const [key, title, placeholder, multiline] of [
      ["name", "Task name", "report", false],
      ["script", "Python script", "scripts/report.py", false],
      ["inputs", "Input files · one per line", "data/sales.csv", true],
      ["outputs", "Output files · one per line", "build/report.md", true],
      ["args", "Script arguments · one per line", "--verbose", true]
    ]) {
      const label = element("label", title);
      const input = element(multiline ? "textarea" : "input");
      if (multiline) input.rows = 2;
      else input.type = "text";
      input.value = task[key];
      input.placeholder = placeholder;
      input.addEventListener("input", () => {
        task[key] = input.value;
        if (key === "name") dependencies();
        update();
      });
      label.append(input);
      grid.append(label);
    }
    if (availableFiles.length) {
      const picker = element("div", undefined, "builder-file-picker");
      const label = element("label", "Find an input in the selected folder");
      const input = element("input");
      input.type = "text";
      input.setAttribute("list", "project-files");
      input.placeholder = "Search file paths";
      label.append(input);
      const add = element("button", "Add input", "button secondary");
      add.type = "button";
      add.addEventListener("click", () => {
        const path = input.value.trim();
        if (!availableFiles.includes(path)) {
          input.setCustomValidity("Choose a file from the selected folder.");
          input.reportValidity();
          return;
        }
        const values = task.inputs.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
        if (!values.includes(path)) values.push(path);
        task.inputs = values.join("\n");
        card.querySelectorAll("textarea")[0].value = task.inputs;
        input.value = "";
        update();
      });
      input.addEventListener("input", () => input.setCustomValidity(""));
      picker.append(label, add);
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
  const list = document.querySelector("#project-files");
  list.replaceChildren(...availableFiles.map(path => {
    const option = element("option");
    option.value = path;
    return option;
  }));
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
document.querySelector("#blank").addEventListener("click", () => {
  tasks = [];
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
  nextId = 3;
  render();
});
download.addEventListener("click", () => {
  const {workflow} = buildWorkflow(tasks);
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
