"""Check the browser builder against real Runledger workflows."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import load_workflow
from runledger.scaffold import script_task

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser builder")
class WorkflowBuilderTests(unittest.TestCase):
    def test_generated_run_commands_execute_the_example(self):
        source = """
          import {buildWorkflow, exampleTasks, workflowRunCommands} from './website/workflow-builder.mjs';
          const {workflow} = buildWorkflow(exampleTasks());
          console.log(JSON.stringify({workflow, commands: workflowRunCommands(workflow).text}));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=ROOT, text=True,
                                capture_output=True, check=True, timeout=30)
        built = json.loads(result.stdout)
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            shutil.copytree(ROOT / "examples/existing-scripts", project,
                            ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
            (project / "workflow.json").write_text(json.dumps(built["workflow"]), encoding="utf-8")
            outputs = []
            for command in built["commands"].splitlines():
                args = shlex.split(command)
                self.assertEqual(args[0], "runledger")
                run = subprocess.run([sys.executable, "-m", "runledger", *args[1:]], cwd=project,
                                     env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True,
                                     text=True, encoding="utf-8", check=True, timeout=60)
                outputs.append(run.stdout)
            self.assertIn("cached", outputs[-1])
            self.assertTrue((project / "build/published.md").is_file())

    def test_inventory_import_preserves_patterns_and_runs(self):
        source = """
          import {buildWorkflow} from './website/workflow-builder.mjs';
          import {importWorkflow} from './website/workflow-import.mjs';
          import {readFileSync} from 'node:fs';
          const imported = importWorkflow(readFileSync(0, 'utf8'));
          imported.tasks[0].passEnv = 'WAREHOUSE_ID';
          console.log(JSON.stringify(buildWorkflow(imported.tasks, imported.metadata).workflow));
        """
        example = ROOT / "examples/inventory"
        result = subprocess.run(["node", "--input-type=module", "-e", source],
                                input=(example / "workflow.json").read_text(encoding="utf-8"),
                                cwd=ROOT, text=True, capture_output=True, check=True, timeout=30)
        document = json.loads(result.stdout)
        self.assertEqual(document["tasks"]["reconcile"]["input_globs"], ["receipts/**/*.csv"])
        self.assertEqual(document["tasks"]["reconcile"]["input_excludes"], ["receipts/drafts/**"])
        self.assertEqual(document["tasks"]["reconcile"]["pass_env"], ["WAREHOUSE_ID"])
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "inventory"
            shutil.copytree(example, project, ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__"))
            path = project / "workflow.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            from unittest.mock import patch
            with patch.dict("os.environ", {"WAREHOUSE_ID": "test"}):
                workflow = load_workflow(path)
                self.assertEqual(run_workflow(workflow)["status"], "succeeded")
                self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["cached", "cached"])
                receipt = project / "receipts/day-01.csv"
                receipt.write_text(receipt.read_text(encoding="utf-8") + "\n", encoding="utf-8")
                self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["succeeded", "succeeded"])

    def test_browser_pattern_matching_agrees_with_python(self):
        import random
        from runledger.patterns import matches_pattern, valid_pattern
        randomizer = random.Random(42)
        patterns = ["receipts/**/*.csv", "**/day-?.[ct]sv", "build/**", "a[!b]*"]
        patterns.extend("a[" + "".join(randomizer.choices("abz-!]^&", k=randomizer.randrange(1, 8))) + "]*"
                        for _ in range(250))
        paths = ["receipts/one.csv", "receipts/2026/day-1.csv", "build/a/b", *("a" + c + "x" for c in "abz-!]^&")]
        pairs = [(pattern, path) for pattern in patterns if valid_pattern(pattern) for path in paths]
        source = """
          import {matchesPattern} from './website/workflow-builder.mjs';
          import {readFileSync} from 'node:fs';
          console.log(JSON.stringify(JSON.parse(readFileSync(0, 'utf8')).map(([p, s]) => matchesPattern(p, s))));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", source], input=json.dumps(pairs),
                                cwd=ROOT, text=True, capture_output=True, check=True, timeout=30)
        self.assertEqual(json.loads(result.stdout), [matches_pattern(pattern, path) for pattern, path in pairs])

    def test_imported_execution_settings_run_with_retries(self):
        source = """
          import {buildWorkflow} from './website/workflow-builder.mjs';
          import {importWorkflow} from './website/workflow-import.mjs';
          import {readFileSync} from 'node:fs';
          const imported = importWorkflow(readFileSync(0, 'utf8'));
          imported.tasks[0].timeout = '10';
          imported.tasks[0].retries = '1';
          console.log(JSON.stringify(buildWorkflow(imported.tasks, imported.metadata).workflow));
        """
        original = {"tasks": {"report": {
            "argv": ["{python}", "report.py"], "inputs": ["report.py"], "outputs": ["report.md"],
            "timeout": 5, "total_timeout": 20, "retries": 0, "retry_delay": 0,
            "retry_codes": [1], "resources": ["warehouse"],
        }}}
        result = subprocess.run(["node", "--input-type=module", "-e", source], input=json.dumps(original),
                                cwd=ROOT, text=True, capture_output=True, check=True, timeout=30)
        document = json.loads(result.stdout)
        self.assertEqual(document["tasks"]["report"]["retry_codes"], [1])
        self.assertEqual(document["tasks"]["report"]["resources"], ["warehouse"])
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            (project / "report.py").write_text(
                "from pathlib import Path\n"
                "marker = Path('attempted')\n"
                "if not marker.exists():\n    marker.touch()\n    raise SystemExit(1)\n"
                "Path('report.md').write_text('complete')\n", encoding="utf-8")
            path = project / "workflow.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            workflow = load_workflow(path)
            self.assertEqual(workflow.tasks["report"].timeout, 10)
            record = run_workflow(workflow)
            self.assertEqual(record["status"], "succeeded", record)
            self.assertEqual([attempt["status"] for attempt in record["tasks"][0]["attempts"]],
                             ["failed", "succeeded"])
            self.assertEqual((project / "report.md").read_text(encoding="utf-8"), "complete")

    def test_generated_workflow_matches_scaffold_and_runs(self):
        source = """
          import {buildWorkflow, exampleTasks} from './website/workflow-builder.mjs';
          console.log(JSON.stringify(buildWorkflow(exampleTasks()).workflow));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=ROOT,
                                text=True, capture_output=True, check=True, timeout=30)
        document = json.loads(result.stdout)
        with tempfile.TemporaryDirectory() as temporary:
            project = (Path(temporary) / "project").resolve()
            shutil.copytree(ROOT / "examples/existing-scripts", project,
                            ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__", "workflow.json"))
            for name, script, inputs, outputs in (
                ("run", "scripts/report.py", ["data/sales.csv"], ["build/report.md"]),
                ("publish", "scripts/publish.py", ["build/report.md"], ["build/published.md"]),
            ):
                expected = script_task(project, project / "workflow.json", script, inputs=inputs, outputs=outputs)
                actual = dict(document["tasks"][name])
                actual.pop("depends_on", None)
                self.assertEqual(actual, expected)
            (project / "workflow.json").write_text(json.dumps(document), encoding="utf-8")
            workflow = load_workflow(project / "workflow.json")
            first = run_workflow(workflow)
            self.assertEqual(first["status"], "succeeded", first)
            report = (project / "build/published.md").read_bytes()
            cached = run_workflow(workflow)
            self.assertEqual({task["name"]: task["status"] for task in cached["tasks"]},
                             {"run": "cached", "publish": "cached"})
            data = project / "data/sales.csv"
            data.write_text(data.read_text(encoding="utf-8") + "Notebook,2\n", encoding="utf-8")
            changed = run_workflow(workflow)
            self.assertEqual({task["name"]: task["status"] for task in changed["tasks"]},
                             {"run": "succeeded", "publish": "succeeded"})
            self.assertNotEqual((project / "build/published.md").read_bytes(), report)

    def test_module_builder_matches_scaffold_and_tracks_relative_imports(self):
        from runledger.scaffold import module_task
        source = """
          import {buildWorkflow, exampleModuleTasks} from './website/workflow-builder.mjs';
          import {importWorkflow} from './website/workflow-import.mjs';
          const generated = buildWorkflow(exampleModuleTasks()).workflow;
          const imported = importWorkflow(JSON.stringify(generated));
          console.log(JSON.stringify(buildWorkflow(imported.tasks, imported.metadata).workflow));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", source], cwd=ROOT,
                                text=True, capture_output=True, check=True, timeout=30)
        document = json.loads(result.stdout)
        with tempfile.TemporaryDirectory() as temporary:
            project = (Path(temporary) / "project").resolve()
            shutil.copytree(ROOT / "examples/module-report", project,
                            ignore=shutil.ignore_patterns(".runledger", "build", "__pycache__", "workflow.json"))
            for name, module, inputs, outputs in (
                ("run", "sales_pipeline.report", ["data/sales.csv"], ["build/report.md"]),
                ("publish", "sales_pipeline.publish", ["build/report.md"], ["build/published.md"]),
            ):
                expected = module_task(project, project / "workflow.json", module, inputs=inputs, outputs=outputs)
                actual = dict(document["tasks"][name])
                actual.pop("depends_on", None)
                self.assertEqual(actual, expected)
            (project / "workflow.json").write_text(json.dumps(document), encoding="utf-8")
            workflow = load_workflow(project / "workflow.json")
            self.assertEqual(run_workflow(workflow)["status"], "succeeded")
            self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["cached", "cached"])
            formatting = project / "src/sales_pipeline/formatting.py"
            formatting.write_text(formatting.read_text(encoding="utf-8").replace("return value", 'return "Item " + value'),
                                  encoding="utf-8")
            self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["succeeded", "succeeded"])
            self.assertIn("Item ", (project / "build/published.md").read_text(encoding="utf-8"))

    def test_public_builder_rejects_modified_assets_before_execution(self):
        from unittest.mock import patch
        from tools.check_published_builder import check_builder
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_published_builder.fetch", return_value=b"modified"), \
                patch("tools.check_published_builder.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differs"):
                check_builder(Path("python"), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_builder_check_runs_generated_example(self):
        import os
        import sys
        from tools.check_published_builder import check_builder
        with tempfile.TemporaryDirectory() as temporary:
            check_builder(Path(sys.executable), Path(temporary), {**os.environ, "PYTHONPATH": str(ROOT)}, published=False)
            self.assertTrue((Path(temporary) / "builder-example/build/published.md").is_file())
            self.assertTrue((Path(temporary) / "builder-module-example/build/published.md").is_file())
