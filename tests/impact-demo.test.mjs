import test from "node:test";
import assert from "node:assert/strict";
import {reportView, scenarioView} from "../website/impact-demo.mjs";

const baseline = {status: "succeeded", tasks: [{name: "run", status: "cached"}, {name: "publish", status: "cached"}],
  report: "# Sales report\n\n| Product | Units |\n| --- | ---: |\n| Notebook | 15 |\n| **Total** | **15** |\n"};

test("scenario view explains reused and executed tasks without modifying the recording", () => {
  const scenario = {...baseline, tasks: [baseline.tasks[0], {name: "publish", status: "succeeded"}]};
  const view = scenarioView(scenario, baseline);
  assert.deepEqual(view.tasks.map(task => task.label), ["Reused", "Executed"]);
  assert.equal(view.report, baseline.report);
  assert.equal(baseline.tasks[0].label, undefined);
});

test("a failed run shows no new report and preserves the baseline for comparison", () => {
  const failed = {status: "failed", tasks: [{name: "run", status: "failed"}, {name: "publish", status: "skipped"}], report: null};
  assert.equal(scenarioView(failed, baseline).report, null);
  assert.match(scenarioView(failed, baseline).note, /no new report/);
  assert.equal(scenarioView(failed, baseline, "before").report, baseline.report);
  assert.equal(reportView(null), null);
});

test("report preview renders the recorded table and review note as text", () => {
  const report = reportView(baseline.report + "\nReviewed for publication.\n");
  assert.equal(report.title, "Sales report");
  assert.deepEqual(report.rows, [{cells: ["Notebook", "15"], total: false}, {cells: ["Total", "15"], total: true}]);
  assert.equal(report.note, "Reviewed for publication.");
});
