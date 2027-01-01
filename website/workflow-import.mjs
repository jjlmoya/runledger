import {buildWorkflow, moduleLayout} from "./workflow-builder.mjs";

const supported = new Set(["argv", "inputs", "outputs", "depends_on", "cache", "python_imports",
  "timeout", "total_timeout", "retries", "retry_delay", "retry_codes", "resources",
  "input_globs", "input_excludes", "require_input_globs", "pass_env"]);
const list = value => Array.isArray(value) && value.every(item =>
  typeof item === "string" && item.length > 0 && !/[\r\n\0]/.test(item) && item.trim() === item);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);

function validExecutionOptions(raw) {
  const positive = value => value === null || (Number.isFinite(value) && value > 0);
  const integer = value => Number.isSafeInteger(value);
  const codes = raw.retry_codes;
  const resources = raw.resources;
  return (!("timeout" in raw) || positive(raw.timeout)) &&
    (!("total_timeout" in raw) || positive(raw.total_timeout)) &&
    (!("retries" in raw) || (integer(raw.retries) && raw.retries >= 0 && raw.retries <= 10)) &&
    (!("retry_delay" in raw) || (Number.isFinite(raw.retry_delay) && raw.retry_delay >= 0 && raw.retry_delay <= 3600)) &&
    (!("retry_codes" in raw) || (Array.isArray(codes) && codes.every(code =>
      integer(code) && code >= -(2 ** 31) && code < 2 ** 32 && code !== 0) && new Set(codes).size === codes.length)) &&
    (!("resources" in raw) || (Array.isArray(resources) && resources.every(resource =>
      typeof resource === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(resource)) &&
      new Set(resources).size === resources.length));
}

// Import only definitions the form can represent without losing information.
export function importWorkflow(source) {
  let document;
  try { document = JSON.parse(source); }
  catch { throw new Error("The selected file is not valid JSON."); }
  if (!object(document) || Object.keys(document).some(key => !["$schema", "tasks"].includes(key)) ||
      ("$schema" in document && (typeof document.$schema !== "string" ||
        !document.$schema || /[\r\n\0]/.test(document.$schema))) ||
      !object(document.tasks) || !Object.keys(document.tasks).length)
    throw new Error("Expected a workflow with a tasks object and an optional $schema.");

  const entries = Object.entries(document.tasks);
  const ids = new Map(entries.map(([name], index) => [name, index + 1]));
  const tasks = entries.map(([name, raw], index) => {
    if (!object(raw)) throw new Error(`${name} must be a task object.`);
    const moduleTask = Array.isArray(raw.argv) && raw.argv[1] === "-m";
    const extra = Object.keys(raw).filter(key => !supported.has(key) && !(moduleTask && key === "env"));
    if (extra.length) throw new Error(`${name} uses advanced fields (${extra.join(", ")}). Edit this workflow in your text editor to preserve them.`);
    if (!validExecutionOptions(raw)) throw new Error(`${name} has invalid timeouts, retries or resources.`);
    if (["input_globs", "input_excludes", "pass_env"].some(key => key in raw && !list(raw[key])) ||
        ("require_input_globs" in raw && typeof raw.require_input_globs !== "boolean"))
      throw new Error(`${name} has invalid input patterns or environment variable names.`);
    const argv = raw.argv;
    if (!list(argv) || argv[0] !== "{python}") throw new Error(`${name} must run a Python script using {python}.`);
    const separator = !moduleTask && argv[1] === "--";
    const module = moduleTask ? argv[2] : "";
    const inputs = raw.inputs ?? [], outputs = raw.outputs ?? [], depends = raw.depends_on ?? [];
    const candidates = moduleTask && Array.isArray(inputs)
      ? inputs.filter(path => typeof path === "string" && moduleLayout(module, path) !== null) : [];
    const script = moduleTask ? (candidates.length === 1 ? candidates[0] : null) : argv[separator ? 2 : 1];
    if (!script || !script.toLowerCase().endsWith(".py"))
      throw new Error(name + " must identify one local Python script or module source.");
    const layout = moduleTask ? moduleLayout(module, script) : null;
    if (moduleTask && (layout === "src/"
      ? !object(raw.env) || Object.keys(raw.env).length !== 1 || raw.env.PYTHONPATH !== "src"
      : "env" in raw && (!object(raw.env) || Object.keys(raw.env).length !== 0)))
      throw new Error(name + " uses an unsupported module environment.");
    if (["inputs", "outputs", "depends_on"].some(key => key in raw && !Array.isArray(raw[key])))
      throw new Error(`${name} has invalid file or dependency lists.`);
    if (!list(inputs) || !inputs.includes(script) || !list(outputs) || !list(depends) ||
        new Set(inputs).size !== inputs.length || new Set(outputs).size !== outputs.length ||
        new Set(depends).size !== depends.length || depends.some(dep => !ids.has(dep)) ||
        ("cache" in raw && typeof raw.cache !== "boolean") || (raw.cache && !outputs.length) ||
        (raw.python_imports != null && raw.python_imports !== script))
      throw new Error(`${name} has fields the builder cannot represent safely. Check its inputs, outputs and dependencies.`);
    const task = {
      id: index + 1, name, script, separator, kind: moduleTask ? "module" : "script", module,
      inputs: inputs.filter(path => path !== script).join("\n"),
      outputs: outputs.join("\n"), args: argv.slice(moduleTask || separator ? 3 : 2).join("\n"),
      depends: depends.map(dep => ids.get(dep)), cache: raw.cache === true, trackImports: raw.python_imports === script,
      timeout: raw.timeout == null ? "" : String(raw.timeout),
      total_timeout: raw.total_timeout == null ? "" : String(raw.total_timeout),
      retries: raw.retries == null ? "" : String(raw.retries),
      retry_delay: raw.retry_delay == null ? "" : String(raw.retry_delay),
      inputGlobs: (raw.input_globs || []).join("\n"),
      inputExcludes: (raw.input_excludes || []).join("\n"),
      passEnv: (raw.pass_env || []).join("\n"), requireInputGlobs: raw.require_input_globs === true,
      original: raw
    };
    task.baseline = {script, inputs: task.inputs, outputs: task.outputs, args: task.args,
      kind: task.kind, module: task.module, layout, cache: task.cache, trackImports: task.trackImports,
      timeout: task.timeout, total_timeout: task.total_timeout, retries: task.retries, retry_delay: task.retry_delay,
      inputGlobs: task.inputGlobs, inputExcludes: task.inputExcludes, passEnv: task.passEnv,
      requireInputGlobs: task.requireInputGlobs};
    return task;
  });
  const metadata = "$schema" in document ? {$schema: document.$schema} : {};
  const result = buildWorkflow(tasks, metadata);
  if (result.errors.length) throw new Error(result.errors.join(" "));
  return {tasks, metadata};
}
