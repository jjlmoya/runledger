import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import unittest

from runledger.doctor import inspect_prerequisites
from runledger.engine import run_workflow
from runledger.impact import analyze_impact
from runledger.model import WorkflowError, load_workflow
from runledger.preview import preview_workflow
from runledger.python_inputs import entry_module, local_python_inputs
from runledger.scaffold import initialize_script_project
from runledger.verify import verify_run
from runledger.watch import watch_snapshot


class PythonInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def scaffold(self, script="report.py"):
        initialize_script_project(self.root, script, outputs=["result.txt"])
        return load_workflow(self.root / "workflow.json")

    def test_import_changes_invalidate_cache_and_ignore_stale_bytecode(self):
        self.write("report.py", "from helper import value\nfrom pathlib import Path\nPath('result.txt').write_text(value())\n")
        helper = self.write("helper.py", "def value(): return 'old'\n")
        timestamp = helper.stat().st_mtime
        py_compile.compile(str(helper), doraise=True)
        workflow = self.scaffold()
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        helper.write_text("def value(): return 'new'\n", encoding="utf-8")
        os.utime(helper, (timestamp, timestamp))
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(preview_workflow(workflow)[0]["status"], "execute")
        second = run_workflow(workflow)
        self.assertEqual(second["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "new")
        self.assertEqual(second["tasks"][0]["provenance"]["python_inputs"], ["helper.py"])

    def test_nested_relative_imports_impact_and_watch(self):
        self.write("report.py", "from package import report\nfrom pathlib import Path\nPath('result.txt').write_text(report.value())\n")
        self.write("package/__init__.py", "")
        self.write("package/report.py", "from .nested import value\n")
        self.write("package/nested/__init__.py", "from .data import value\n")
        self.write("package/nested/data.py", "def value(): return 'one'\n")
        workflow = self.scaffold()
        expected = ("package/__init__.py", "package/nested/__init__.py", "package/nested/data.py", "package/report.py")
        self.assertEqual(local_python_inputs(workflow, "report.py"), expected)
        before = watch_snapshot(workflow)
        self.write("package/nested/data.py", "def value(): return 'two'\n")
        self.assertNotEqual(before, watch_snapshot(workflow))
        impact = analyze_impact(workflow, ["package/nested/data.py"])
        self.assertEqual(impact["tasks"][0]["inputs"], ["package/nested/data.py"])
        (self.root / "package/nested/data.py").unlink()
        deleted = analyze_impact(workflow, ["package/nested/data.py"])
        self.assertEqual(deleted["tasks"][0]["inputs"], ["package/nested/data.py"])

    def test_new_local_module_is_discovered_and_verified(self):
        self.write("report.py", "try:\n import optional_local\nexcept ImportError:\n optional_local = None\n"
                   "from pathlib import Path\nPath('result.txt').write_text(str(optional_local is not None))\n")
        workflow = self.scaffold()
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.write("optional_local.py", "value = 1\n")
        verification = verify_run(first["id"], self.root, inputs=True)
        self.assertEqual(verification["status"], "changed")
        self.assertEqual(verification["python_input_changes"][0]["added"], ["optional_local.py"])
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "True")

    def test_project_pythonpath_and_src_layout_are_tracked(self):
        self.write("report.py", "from demo import value\nfrom pathlib import Path\nPath('result.txt').write_text(value)\n")
        self.write("lib/demo/__init__.py", "from .data import value\n")
        self.write("lib/demo/data.py", "value = 'one'\n")
        workflow = self.scaffold()
        document = json.loads((self.root / "workflow.json").read_text())
        document["tasks"]["run"]["env"] = {"PYTHONPATH": "lib"}
        (self.root / "workflow.json").write_text(json.dumps(document), encoding="utf-8")
        workflow = load_workflow(self.root / "workflow.json")
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.assertIn("lib/demo/data.py", first["tasks"][0]["provenance"]["python_inputs"])
        self.write("lib/demo/data.py", "value = 'two'\n")
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "two")
        self.write("src/other/__init__.py", "")
        self.write("src/other/data.py", "value = 1\n")
        self.write("report.py", "from other.data import value\n")
        self.assertIn("src/other/data.py", local_python_inputs(workflow, "report.py"))

    def test_module_entry_tracks_package_initializers_and_relative_imports(self):
        self.write("pkg/__init__.py", "from .settings import prefix\n")
        self.write("pkg/settings.py", "prefix = 'one'\n")
        self.write("pkg/report.py", "from .nested import value\nfrom . import prefix\n"
                   "from pathlib import Path\nPath('result.txt').write_text(prefix + value)\n")
        self.write("pkg/nested/__init__.py", "from .data import value\n")
        self.write("pkg/nested/data.py", "value = 'a'\n")
        path = self.write("workflow.json", json.dumps({"tasks": {
            "report": {"argv": ["{python}", "-m", "pkg.report"], "inputs": ["pkg/report.py"],
                       "python_imports": "pkg/report.py", "outputs": ["result.txt"], "cache": True}
        }}))
        workflow = load_workflow(path)
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "onea")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        inputs = first["tasks"][0]["provenance"]["python_inputs"]
        self.assertEqual(inputs, ["pkg/__init__.py", "pkg/nested/__init__.py", "pkg/nested/data.py", "pkg/settings.py"])
        snapshot = watch_snapshot(workflow)
        self.write("pkg/nested/data.py", "value = 'b'\n")
        self.assertNotEqual(snapshot, watch_snapshot(workflow))
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "changed")
        self.assertEqual(analyze_impact(workflow, ["pkg/nested/data.py"])["tasks"][0]["name"], "report")
        self.assertEqual(preview_workflow(workflow)[0]["status"], "execute")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "oneb")
        self.write("pkg/settings.py", "prefix = 'two'\n")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "twob")

    def test_package_main_entry_tracks_package_and_rejects_mismatched_paths(self):
        self.assertEqual(entry_module(["python", "-m", "pkg"], "src/pkg/__main__.py"), "pkg.__main__")
        self.assertEqual(entry_module(["python", "-m", "pkg.report"], "src/pkg/report.py"), "pkg.report")
        self.assertIsNone(entry_module(["python", "-m", "pkg.report"], "other/report.py"))
        self.assertIsNone(entry_module(["python", "script.py"], "script.py"))
        self.assertIsNone(entry_module(None, "script.py"))
        self.write("pkg/__init__.py", "from .settings import value\n")
        self.write("pkg/settings.py", "value = 'ready'\n")
        self.write("pkg/__main__.py", "from . import value\nfrom pathlib import Path\n"
                   "Path('result.txt').write_text(value)\n")
        path = self.write("workflow.json", json.dumps({"tasks": {
            "run": {"argv": ["{python}", "-m", "pkg"], "inputs": ["pkg/__main__.py"],
                    "python_imports": "pkg/__main__.py", "outputs": ["result.txt"], "cache": True}
        }}))
        result = run_workflow(load_workflow(path))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["tasks"][0]["provenance"]["python_inputs"], ["pkg/__init__.py", "pkg/settings.py"])
        self.assertEqual((self.root / "result.txt").read_text(), "ready")

    def test_module_entry_uses_task_working_directory(self):
        self.write("app/pkg/__init__.py", "")
        self.write("app/pkg/report.py", "from .data import value\nfrom pathlib import Path\n"
                   "Path('result.txt').write_text(value)\n")
        self.write("app/pkg/data.py", "value = 'one'\n")
        path = self.write("workflow.json", json.dumps({"tasks": {
            "report": {"argv": ["{python}", "-m", "pkg.report"], "cwd": "app",
                       "inputs": ["app/pkg/report.py"], "python_imports": "app/pkg/report.py",
                       "outputs": ["app/result.txt"], "cache": True}
        }}))
        workflow = load_workflow(path)
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded")
        self.assertIn("app/pkg/data.py", first["tasks"][0]["provenance"]["python_inputs"])
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        self.write("app/pkg/data.py", "value = 'two'\n")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")
        self.assertEqual((self.root / "app/result.txt").read_text(), "two")

    def test_scaffold_can_disable_import_tracking(self):
        self.write("report.py", "pass\n")
        initialize_script_project(self.root, "report.py", track_python_imports=False)
        task = json.loads((self.root / "workflow.json").read_text())["tasks"]["run"]
        self.assertNotIn("python_imports", task)

    def test_cli_can_disable_tracking_for_init_and_added_tasks(self):
        self.write("report.py", "pass\n")
        def cli(*args):
            env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
            subprocess.run([sys.executable, "-m", "runledger", *args], cwd=self.root, env=env,
                           check=True, capture_output=True)
        cli("init", ".", "--script", "report.py", "--no-python-imports")
        cli("task", "add", "workflow.json", "other", "--script", "report.py", "--no-python-imports")
        tasks = json.loads((self.root / "workflow.json").read_text())["tasks"]
        self.assertNotIn("python_imports", tasks["run"])
        self.assertNotIn("python_imports", tasks["other"])

    def test_generated_module_requires_a_dependency(self):
        self.write("report.py", "import generated\nfrom pathlib import Path\nPath('result.txt').write_text(generated.value)\n")
        self.write("produce.py", "from pathlib import Path\nPath('generated.py').write_text(\"value = 'ready'\\n\")\n")
        document = {"tasks": {
            "produce": {"argv": ["{python}", "produce.py"], "inputs": ["produce.py"], "outputs": ["generated.py"]},
            "report": {"argv": ["{python}", "report.py"], "inputs": ["report.py"], "python_imports": "report.py",
                       "outputs": ["result.txt"], "cache": True}
        }}
        path = self.write("workflow.json", json.dumps(document))
        workflow = load_workflow(path)
        result = run_workflow(workflow, ["report"])
        self.assertEqual(result["status"], "failed")
        document["tasks"]["report"]["depends_on"] = ["produce"]
        path.write_text(json.dumps(document), encoding="utf-8")
        result = run_workflow(load_workflow(path), ["report"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "ready")

    def test_invalid_source_is_reported_without_executing(self):
        self.write("report.py", "import helper\n")
        self.write("helper.py", "def broken(:\n")
        workflow = self.scaffold()
        diagnostics = inspect_prerequisites(workflow)
        self.assertIn("python_imports_unavailable", [issue["code"] for issue in diagnostics["issues"]])
        self.assertEqual(run_workflow(workflow)["status"], "failed")
        self.assertFalse((self.root / "result.txt").exists())

    def test_import_source_must_be_an_explicit_input(self):
        self.write("report.py", "pass\n")
        path = self.write("workflow.json", json.dumps({"tasks": {
            "report": {"argv": ["{python}", "report.py"], "python_imports": "report.py"}
        }}))
        with self.assertRaises(WorkflowError):
            load_workflow(path)


if __name__ == "__main__":
    unittest.main()
