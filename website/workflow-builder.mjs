// Build the same Python-script task definitions produced by runledger init.
const validName = /^[A-Za-z0-9][A-Za-z0-9_-]*$/;

// Produce commands only for validated task names, which are safe shell arguments.
export function workflowRunCommands(workflow, selected = null) {
  if (!workflow?.tasks || typeof workflow.tasks !== "object") return null;
  const names = Object.keys(workflow.tasks);
  if (!names.length || names.some(name => !validName.test(name))) return null;
  const dependencies = new Set(names.flatMap(name => workflow.tasks[name].depends_on || []));
  const terminals = names.filter(name => !dependencies.has(name));
  const target = selected === "" ? "" : terminals.includes(selected) ? selected : terminals.length === 1 ? terminals[0] : "";
  const suffix = target ? " " + target : "";
  return {terminals, target, text: [
    "runledger doctor workflow.json" + suffix,
    "runledger run workflow.json" + suffix + " --explain",
    "runledger run workflow.json" + suffix + " --explain"
  ].join("\n")};
}

// Add an input and connect its producer when another task declares that output.
export function withTaskInput(task, path, tasks) {
  path = path.trim();
  const key = value => value.normalize("NFC").toLowerCase();
  if (!validPath(path)) throw new Error("Choose a valid project-relative file.");
  if (key(path) === key(task.script.trim()) || lines(task.outputs).some(output => key(output) === key(path)))
    throw new Error("This file is already the task's script or output.");
  const inputs = lines(task.inputs);
  if (inputs.some(input => key(input) === key(path))) throw new Error("This input is already listed.");
  const producer = tasks.find(other => other.id !== task.id && lines(other.outputs).some(output => key(output) === key(path)));
  const depends = [...(task.depends || [])];
  const addedDependency = !!producer && !depends.includes(producer.id);
  if (addedDependency) depends.push(producer.id);
  return {inputs: [...inputs, path].join("\n"), depends, producer: addedDependency ? producer.name.trim() : null};
}

function validPath(path) {
  if (!path || path.length > 4096 || /\p{C}/u.test(path) || /[\\\\:\u0000-\u001f\u007f-\u009f<>"|?*]/u.test(path)) return false;
  const parts = path.split("/");
  return !parts.some(part => !part || part === "." || part === ".." ||
    [".git", ".runledger"].includes(part.toLowerCase()) || /[ .]$/.test(part) ||
    /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)/i.test(part));
}

export function validPattern(pattern) {
  if (!pattern || pattern.length > 4096 || /[\\\0\r\n]/.test(pattern) || /^[A-Za-z]:/.test(pattern)) return false;
  return pattern.split("/").every(part => part && part !== "." && part !== ".." &&
    ![".git", ".runledger"].includes(part.toLowerCase()) && (!part.includes("**") || part === "**"));
}

// Match a single path component without allowing wildcards to cross a slash.
function matchComponent(pattern, name) {
  const chars = Array.from(pattern), input = Array.from(name);
  const tokens = [];
  for (let i = 0; i < chars.length; i++) {
    const c = chars[i];
    if (c === "*") { if (tokens.at(-1) !== "*") tokens.push("*"); }
    else if (c === "?") tokens.push(() => true);
    else if (c === "[") {
      let end = i + 1;
      if (chars[end] === "!") end++;
      if (chars[end] === "]") end++;
      while (end < chars.length && chars[end] !== "]") end++;
      if (end === chars.length) tokens.push(value => value === "[");
      else {
        const content = chars.slice(i + 1, end);
        const chunks = [];
        let start = 0, search = content[0] === "!" ? 2 : 1;
        for (; search < content.length; search++) {
          if (content[search] !== "-") continue;
          chunks.push(content.slice(start, search));
          start = search + 1;
          search += 2;
        }
        if (start < content.length) chunks.push(content.slice(start));
        else if (chunks.length) chunks.at(-1).push("-");
        for (let j = chunks.length - 1; j > 0; j--) {
          if (chunks[j - 1].at(-1).codePointAt(0) > chunks[j][0].codePointAt(0)) {
            chunks[j - 1].pop();
            chunks[j - 1].push(...chunks[j].slice(1));
            chunks.splice(j, 1);
          }
        }
        const negate = chunks[0]?.[0] === "!";
        if (negate) chunks[0].shift();
        const escaped = chunks.map(chunk => chunk.map(char => "\\u{" + char.codePointAt(0).toString(16) + "}").join("")).join("-");
        const matcher = escaped ? new RegExp("^[" + (negate ? "^" : "") + escaped + "]$", "u") : null;
        tokens.push(value => matcher ? matcher.test(value) : negate);
        i = end;
      }
    } else tokens.push(value => value === c);
  }
  let positions = new Set([0]);
  for (const token of tokens) {
    if (token === "*") {
      const first = Math.min(...positions);
      positions = new Set(Array.from({length: Math.max(0, input.length - first + 1)}, (_, n) => first + n));
    } else positions = new Set([...positions].filter(index => index < input.length && token(input[index])).map(index => index + 1));
    if (!positions.size) return false;
  }
  return positions.has(input.length);
}

export function matchesPattern(pattern, path) {
  const parts = pattern.split("/"), names = path.split("/");
  if (names.some(part => [".git", ".runledger"].includes(part.toLowerCase()))) return false;
  let positions = new Set([0]);
  for (const part of parts) {
    if (part === "**") {
      const first = Math.min(...positions);
      positions = new Set(Array.from({length: Math.max(0, names.length - first + 1)}, (_, n) => first + n));
    } else positions = new Set([...positions].filter(index => index < names.length &&
      matchComponent(part, names[index])).map(index => index + 1));
    if (!positions.size) return false;
  }
  return positions.has(names.length);
}

export function lines(value) {
  return value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
}

const executionFields = ["timeout", "total_timeout", "retries", "retry_delay"];
const inputFields = {inputGlobs: "input_globs", inputExcludes: "input_excludes", passEnv: "pass_env"};

function inputSettings(task, errors) {
  const globs = lines(task.inputGlobs || ""), excludes = lines(task.inputExcludes || "");
  const env = lines(task.passEnv || "");
  const name = task.name || "Task";
  for (const [field, values] of [["input globs", globs], ["exclusions", excludes]]) {
    if (values.some(value => !validPattern(value)) || new Set(values).size !== values.length)
      errors.push(`${name} has invalid or duplicate ${field}.`);
  }
  if ((excludes.length || task.requireInputGlobs) && !globs.length)
    errors.push(`${name} needs an input glob for exclusions or required matches.`);
  const envKeys = env.map(key => key.toUpperCase());
  const moduleEnv = task.kind === "module" && moduleLayout((task.module || "").trim(), task.script.trim()) === "src/";
  if (env.some(key => !/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) || new Set(envKeys).size !== env.length ||
      (moduleEnv && envKeys.includes("PYTHONPATH")))
    errors.push(`${name} needs unique environment variable names without overlap with its module environment.`);
  return {input_globs: globs, input_excludes: excludes, pass_env: env, require_input_globs: !!task.requireInputGlobs};
}

function executionSettings(task, errors) {
  const values = {};
  for (const field of executionFields) {
    const text = (task[field] ?? "").trim();
    if (!text) continue;
    const value = Number(text);
    const numeric = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(text) && Number.isFinite(value);
    const valid = numeric && (field === "retries" ? Number.isSafeInteger(value) && value <= 10
      : field === "retry_delay" ? value <= 3600 : value > 0);
    if (!valid) errors.push(`${task.name || "Task"} has an invalid ${field} value.`);
    else values[field] = value;
  }
  return values;
}

// Match the source locations used by Runledger's module scaffolder.
export function moduleSources(module) {
  if (typeof module !== "string" || !module ||
      !module.split(".").every(part => /^[_\p{XID_Start}][_\p{XID_Continue}]*$/u.test(part))) return [];
  const path = module.split(".").join("/");
  return ["", "src/"].flatMap(prefix => [prefix + path + ".py", prefix + path + "/__main__.py"]);
}

export function moduleLayout(module, source) {
  if (!moduleSources(module).includes(source)) return null;
  const rootPath = module.split(".").join("/");
  return source === rootPath + ".py" || source === rootPath + "/__main__.py" ? "" : "src/";
}

export function buildWorkflow(tasks, metadata = {}, knownFiles = []) {
  const errors = [], names = new Map(), nameKeys = new Set(), outputs = new Map();
  const settings = new Map(), inputsByTask = new Map(), outputFiles = [];
  if (!tasks.length) errors.push("Add at least one task.");
  for (const task of tasks) {
    settings.set(task, executionSettings(task, errors));
    inputsByTask.set(task, inputSettings(task, errors));
    const name = task.name.trim();
    if (!validName.test(name)) errors.push("Task names must start with a letter or number and use letters, numbers, _ or -.");
    if (nameKeys.has(name.toLowerCase())) errors.push("Duplicate task name: " + name + ".");
    nameKeys.add(name.toLowerCase());
    names.set(name, task);
    const script = task.script.trim(), inputs = lines(task.inputs), declared = lines(task.outputs);
    if (!validPath(script) || !script.toLowerCase().endsWith(".py"))
      errors.push((name || "Task") + " needs a project-relative .py source path.");
    if (task.kind === "module" && moduleLayout((task.module || "").trim(), script) === null)
      errors.push((name || "Task") + " needs a dotted module name and its matching source path, with an optional src/ prefix.");
    if (task.kind === "module" && moduleSources((task.module || "").trim()).filter(path => knownFiles.includes(path)).length > 1)
      errors.push((name || "Task") + " has multiple module sources in the selected folder.");
    for (const path of [...inputs, ...declared])
      if (!validPath(path)) errors.push(`${name || "Task"} has an invalid project-relative path: ${path}.`);
    if (new Set(inputs).size !== inputs.length || new Set(declared).size !== declared.length)
      errors.push(`${name || "Task"} has duplicate file paths.`);
    for (const path of declared) {
      const key = path.normalize("NFC").toLowerCase();
      if (outputs.has(key)) errors.push(`Multiple tasks write ${path}.`);
      outputs.set(key, name);
      outputFiles.push([path, name]);
    }
    if ([script, ...inputs].some(path => declared.includes(path)))
      errors.push(`${name || "Task"} cannot read and write the same file.`);
  }
  const visiting = new Set(), ancestors = new Map();
  function visit(name) {
    if (ancestors.has(name)) return ancestors.get(name);
    if (visiting.has(name)) { errors.push(`Dependency cycle involving ${name}.`); return new Set(); }
    const task = names.get(name);
    if (!task) { errors.push(`Unknown dependency: ${name}.`); return new Set(); }
    visiting.add(name);
    const result = new Set();
    for (const dep of task.depends || []) {
      const other = tasks.find(candidate => candidate.id === dep);
      if (!other) { errors.push("A dependency was removed. Select it again."); continue; }
      const parent = other.name.trim();
      result.add(parent);
      for (const ancestor of visit(parent)) result.add(ancestor);
    }
    visiting.delete(name);
    ancestors.set(name, result);
    return result;
  }
  for (const name of names.keys()) visit(name);
  for (const [name, task] of names) {
    for (const path of [task.script.trim(), ...lines(task.inputs)]) {
      const owner = outputs.get(path.normalize("NFC").toLowerCase());
      if (owner && owner !== name && !ancestors.get(name)?.has(owner))
        errors.push(`${name} reads ${path} from ${owner}. Add a dependency on ${owner}.`);
    }
    const {input_globs: globs, input_excludes: excludes} = inputsByTask.get(task);
    for (const [path, owner] of outputFiles) {
      if (globs.some(pattern => matchesPattern(pattern, path)) &&
          !excludes.some(pattern => matchesPattern(pattern, path)) && !ancestors.get(name)?.has(owner))
        errors.push(`${name} reads ${path} from ${owner}. Add a dependency on ${owner}.`);
    }
  }
  if (errors.length) return {errors: [...new Set(errors)], workflow: null};
  const entries = tasks.map(task => {
    const name = task.name.trim(), script = task.script.trim();
    const declared = lines(task.outputs);
    const inputs = lines(task.inputs);
    const args = lines(task.args);
    const dependencies = (task.depends || []).map(id => tasks.find(candidate => candidate.id === id).name.trim());
    const cache = declared.length > 0 && task.cache !== false;
    const trackImports = task.trackImports !== false;
    const kind = task.kind || "script", module = (task.module || "").trim();
    const layout = kind === "module" ? moduleLayout(module, script) : null;
    const argv = kind === "module" ? ["{python}", "-m", module, ...args]
      : ["{python}", ...(task.separator === false ? [] : ["--"]), script, ...args];
    const original = task.original, baseline = task.baseline;
    let definition;
    if (original && baseline) {
      // Preserve omitted fields and the original ordering when a field is unchanged.
      definition = {...original};
      for (const field of executionFields) {
        if ((task[field] ?? "") !== (baseline[field] ?? "")) {
          if (field in settings.get(task)) definition[field] = settings.get(task)[field];
          else delete definition[field];
        }
      }
      for (const [key, field] of Object.entries(inputFields)) {
        if ((task[key] || "") !== (baseline[key] || "")) {
          const values = inputsByTask.get(task)[field];
          if (values.length) definition[field] = values;
          else delete definition[field];
        }
      }
      if (!!task.requireInputGlobs !== !!baseline.requireInputGlobs) {
        if (task.requireInputGlobs) definition.require_input_globs = true;
        else delete definition.require_input_globs;
      }
      if (script !== baseline.script || task.args !== baseline.args || kind !== baseline.kind || module !== baseline.module)
        definition.argv = argv;
      if (script !== baseline.script || kind !== baseline.kind || module !== baseline.module) {
        if (kind === "module" && layout === "src/") definition.env = {PYTHONPATH: "src"};
        else if (baseline.kind === "module" && (baseline.layout === "src/" || kind !== "module")) delete definition.env;
      }
      if (script !== baseline.script || task.inputs !== baseline.inputs)
        definition.inputs = [...new Set([script, ...inputs])];
      if (task.outputs !== baseline.outputs) definition.outputs = declared;
      if (cache !== baseline.cache) definition.cache = cache;
      if (trackImports !== baseline.trackImports || script !== baseline.script) {
        if (kind === "module" && layout === "src/") definition.env = {PYTHONPATH: "src"};
      if (trackImports) definition.python_imports = script;
        else delete definition.python_imports;
      }
      if (JSON.stringify(dependencies) !== JSON.stringify(original.depends_on || [])) {
        if (dependencies.length) definition.depends_on = dependencies;
        else delete definition.depends_on;
      }
    } else {
      definition = {
        argv,
        inputs: [...new Set([script, ...inputs])],
        outputs: declared, cache, ...settings.get(task)
      };
      for (const [field, value] of Object.entries(inputsByTask.get(task))) {
        if (Array.isArray(value) ? value.length : value) definition[field] = value;
      }
      if (kind === "module" && layout === "src/") definition.env = {PYTHONPATH: "src"};
      if (trackImports) definition.python_imports = script;
      if (dependencies.length) definition.depends_on = dependencies;
    }
    return [name, definition];
  });
  return {errors: [], workflow: {...metadata, tasks: Object.fromEntries(entries)}};
}

export const exampleTasks = () => [
  {id: 1, name: "run", script: "scripts/report.py", inputs: "data/sales.csv", outputs: "build/report.md", args: "", depends: []},
  {id: 2, name: "publish", script: "scripts/publish.py", inputs: "build/report.md", outputs: "build/published.md", args: "", depends: [1]}
];

export const exampleModuleTasks = () => [
  {id: 1, name: "run", kind: "module", module: "sales_pipeline.report", script: "src/sales_pipeline/report.py",
    inputs: "data/sales.csv", outputs: "build/report.md", args: "", depends: []},
  {id: 2, name: "publish", kind: "module", module: "sales_pipeline.publish", script: "src/sales_pipeline/publish.py",
    inputs: "build/report.md", outputs: "build/published.md", args: "", depends: [1]}
];

// Directory selection supplies names only. Ignore common dependency and metadata folders.
export function projectFiles(relativePaths) {
  const paths = new Set();
  for (const relative of relativePaths) {
    const parts = relative.split("/");
    if (parts.length < 2) continue;
    const path = parts.slice(1).join("/");
    if (parts.slice(1).some(part => part.startsWith(".") ||
        ["node_modules", "__pycache__", "venv", "site-packages"].includes(part.toLowerCase()))) continue;
    if (validPath(path) && path === path.trim()) paths.add(path);
  }
  const sorted = [...paths].sort();
  const files = sorted.slice(0, 5000);
  return {files, scripts: files.filter(path => path.toLowerCase().endsWith(".py")), omitted: sorted.length - files.length};
}

export function taskFromScript(id, script, tasks) {
  const stem = script.split("/").at(-1).replace(/\.py$/i, "").replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/^[^A-Za-z0-9]+/, "") || "task";
  const used = new Set(tasks.map(task => task.name.trim().toLowerCase()));
  let name = stem, suffix = 2;
  while (used.has(name.toLowerCase())) name = `${stem}_${suffix++}`;
  return {id, name, script, inputs: "", outputs: "", args: "", depends: []};
}
