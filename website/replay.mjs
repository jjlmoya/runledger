// Replay the order of recorded events without executing workflow commands.
export function stateAt(recording, position) {
  const index = Math.max(0, Math.min(recording.steps.length, Math.trunc(position) || 0));
  const tasks = recording.tasks.map(task => ({...task, status: "pending"}));
  const byName = new Map(tasks.map(task => [task.name, task]));
  let status = "ready";
  for (const step of recording.steps.slice(0, index)) {
    if (step.task) {
      if (byName.has(step.task)) byName.get(step.task).status = step.status;
      status = "running";
    } else {
      status = step.status;
    }
  }
  return {index, status, tasks, event: index ? recording.steps[index - 1] : null};
}

function initialize() {
  const element = id => document.getElementById(id);
  const select = element("recording"), play = element("play"), step = element("step");
  const reset = element("reset"), position = element("position");
  let recordings = [], current, index = 0, timer = null;
  const labels = {fresh: "Fresh run", cached: "Cached run", failed: "Failed run"};
  const label = value => value.charAt(0).toUpperCase() + value.slice(1);

  function pause() {
    if (timer !== null) clearInterval(timer);
    timer = null;
    play.textContent = "Play";
  }

  function render() {
    const state = stateAt(current, index);
    position.value = String(state.index);
    element("progress").textContent = `Event ${state.index} of ${current.steps.length}`;
    element("run-status").textContent = label(state.status);
    element("run-status").className = `status-pill ${state.status}`;
    const event = state.event;
    element("event").textContent = !event ? "Ready to replay the first event." :
      event.task ? `${event.task} · ${label(event.status)}` : `Run finished · ${label(event.status)}`;
    const cards = state.tasks.map(task => {
      const card = document.createElement("article");
      card.className = "task-card";
      const title = document.createElement("h3");
      title.textContent = task.name;
      const badge = document.createElement("span");
      badge.className = `status-pill ${task.status}`;
      badge.textContent = label(task.status);
      const dependencies = document.createElement("p");
      dependencies.textContent = task.depends_on.length ? `Depends on ${task.depends_on.join(", ")}` : "No prerequisites";
      card.append(title, badge, dependencies);
      return card;
    });
    element("task-list").replaceChildren(...cards);
    element("report").href = current.report;
    step.disabled = index >= current.steps.length;
  }

  function advance() {
    if (index < current.steps.length) index++;
    render();
    if (index >= current.steps.length) pause();
  }

  function choose() {
    pause();
    current = recordings[Number(select.value)];
    index = 0;
    position.max = String(current.steps.length);
    render();
  }

  play.addEventListener("click", () => {
    if (timer !== null) return pause();
    if (index >= current.steps.length) index = 0;
    render();
    play.textContent = "Pause";
    timer = setInterval(advance, 700);
  });
  step.addEventListener("click", () => { pause(); advance(); });
  reset.addEventListener("click", () => { pause(); index = 0; render(); });
  position.addEventListener("input", () => { pause(); index = Number(position.value); render(); });
  select.addEventListener("change", choose);

  fetch("recordings.json").then(response => {
    if (!response.ok) throw new Error("Recording unavailable");
    return response.json();
  }).then(data => {
    recordings = data;
    recordings.forEach((recording, i) => {
      const option = document.createElement("option");
      option.value = String(i);
      option.textContent = labels[recording.name] || recording.name;
      select.append(option);
    });
    select.disabled = play.disabled = reset.disabled = position.disabled = false;
    choose();
  }).catch(() => {
    element("progress").textContent = "Could not load the recording. Open the full report from the home page.";
  });
}

if (typeof document !== "undefined") initialize();
