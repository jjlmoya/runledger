import test from "node:test";
import assert from "node:assert/strict";
import {stateAt} from "../website/replay.mjs";

const recording = {
  tasks: [{name: "collect", depends_on: []}, {name: "publish", depends_on: ["collect"]}],
  steps: [
    {task: "collect", status: "running"},
    {task: "collect", status: "failed"},
    {task: "publish", status: "skipped"},
    {status: "failed"},
  ],
};

test("replay preserves task dependencies and recorded transitions", () => {
  const initial = stateAt(recording, 0);
  assert.equal(initial.status, "ready");
  assert.deepEqual(initial.tasks.map(task => task.status), ["pending", "pending"]);
  assert.equal(stateAt(recording, 1).tasks[0].status, "running");
  const final = stateAt(recording, 4);
  assert.equal(final.status, "failed");
  assert.deepEqual(final.tasks.map(task => task.status), ["failed", "skipped"]);
  assert.deepEqual(final.tasks[1].depends_on, ["collect"]);
  assert.equal(recording.tasks[0].status, undefined);
});

test("seeking clamps to the available events", () => {
  assert.equal(stateAt(recording, -10).index, 0);
  assert.equal(stateAt(recording, 100).index, 4);
  assert.equal(stateAt(recording, 2.9).index, 2);
});
