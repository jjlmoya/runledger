import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.scaffold import initialize_script_project


class ModuleScaffoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def cli(self, *args):
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        return subprocess.run([sys.executable, "-m", "runledger", *map(str, args)], cwd=self.root, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_src_module_and_package_added_and_cached(self):
        self.write("src/sales/__init__.py", "")
        self.write("src/sales/data.py", "value = 'one'\n")
        self.write("src/sales/report.py", "from .data import value\nfrom pathlib import Path\n"
                   "Path('report.txt').write_text(value)\n")
        self.write("src/sales/__main__.py", "from pathlib import Path\n"
                   "Path('published.txt').write_text(Path('report.txt').read_text())\n")
        result = self.cli("init", ".", "--module", "sales.report", "--output", "report.txt", "--language", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("task", "add", "workflow.json", "publish", "--module", "sales",
                          "--input", "report.txt", "--output", "published.txt", "--depends-on", "run")
        self.assertEqual(result.returncode, 0, result.stderr)
        workflow = load_workflow(self.root / "workflow.json")
        self.assertEqual(workflow.tasks["run"].argv[1:], ("-m", "sales.report"))
        self.assertEqual(workflow.tasks["run"].env, {"PYTHONPATH": "src"})
        self.assertEqual(workflow.tasks["publish"].python_imports, "src/sales/__main__.py")
        self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["succeeded", "succeeded"])
        self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["cached", "cached"])
        self.write("src/sales/data.py", "value = 'two'\n")
        self.assertEqual([task["status"] for task in run_workflow(workflow)["tasks"]], ["succeeded", "succeeded"])
        self.assertEqual((self.root / "published.txt").read_text(), "two")

    def test_root_module_and_arguments(self):
        self.write("report.py", "import sys\nfrom pathlib import Path\nPath('result.txt').write_text(sys.argv[1])\n")
        result = self.cli("init", ".", "--module", "report", "--output", "result.txt", "--arg=--daily")
        self.assertEqual(result.returncode, 0, result.stderr)
        workflow = load_workflow(self.root / "workflow.json")
        self.assertEqual(workflow.tasks["run"].env, {})
        self.assertEqual(run_workflow(workflow)["status"], "succeeded")
        self.assertEqual((self.root / "result.txt").read_text(), "--daily")

    def test_invalid_missing_ambiguous_and_conflicting_sources_leave_no_workflow(self):
        self.write("report.py", "pass\n")
        self.write("src/report.py", "pass\n")
        for module in ("../report", "missing", "report", "a..b"):
            result = self.cli("init", ".", "--module", module, "--language", "en")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse((self.root / "workflow.json").exists())
        result = self.cli("init", ".", "--module", "report", "--script", "report.py")
        self.assertEqual(result.returncode, 2)
        (self.root / "report.py").unlink()
        result = self.cli("init", ".", "--module", "report", "--pass-env", "PYTHONPATH", "--language", "en")
        self.assertEqual(result.returncode, 2)
        self.assertIn("PYTHONPATH", result.stderr)
        self.assertFalse((self.root / "workflow.json").exists())
        with self.assertRaises(WorkflowError):
            initialize_script_project(self.root, "src/report.py", module="report")


if __name__ == "__main__":
    unittest.main()
