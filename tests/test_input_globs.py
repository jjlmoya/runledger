import json
from fnmatch import fnmatchcase
from functools import lru_cache
from itertools import product
import sys
import tempfile
import unittest
from pathlib import Path

from link_support import symlink
from runledger.doctor import inspect_prerequisites
from runledger.engine import run_workflow
from runledger.impact import analyze_impact
from runledger.model import WorkflowError, load_workflow
from runledger.patterns import _match, expand_patterns, matches_pattern
from runledger.preview import preview_workflow
from runledger.verify import verify_run


class InputGlobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def workflow(self, tasks):
        path = self.root / "workflow.json"
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(path)

    def test_patterns_are_root_relative_and_double_star_matches_zero_directories(self):
        self.assertTrue(matches_pattern("data/**/*.csv", "data/a.csv"))
        self.assertTrue(matches_pattern("data/**/*.csv", "data/nested/b.csv"))
        self.assertFalse(matches_pattern("data/*.csv", "data/nested/b.csv"))
        self.assertFalse(matches_pattern("*.csv", "data/a.csv"))
        self.assertFalse(matches_pattern("*.csv", "A.CSV"))
        for pattern in ("../*.csv", "/tmp/*", ".runledger/*", ".git/**", "a\\b", "a/**b", "C:/x"):
            with self.subTest(pattern=pattern), self.assertRaises(WorkflowError):
                self.workflow({"a": {"argv": [sys.executable], "input_globs": [pattern]}})

    def test_deep_patterns_do_not_exhaust_the_call_stack(self):
        self.assertTrue(matches_pattern("**/" * 1500 + "*.csv", "a.csv"))
        self.assertFalse(matches_pattern("**/" * 1500 + "*.csv", "a.txt"))
        self.assertTrue(matches_pattern("*/" * 1500 + "a.csv", "x/" * 1500 + "a.csv"))

    def test_segment_matching_agrees_with_recursive_reference(self):
        def reference(parts, names, prefix):
            @lru_cache(None)
            def visit(i, j):
                if j == len(names):
                    return prefix or all(part == "**" for part in parts[i:])
                if i == len(parts):
                    return False
                if parts[i] == "**":
                    return visit(i + 1, j) or visit(i, j + 1)
                return fnmatchcase(names[j], parts[i]) and visit(i + 1, j + 1)
            return visit(0, 0)

        for size in range(1, 4):
            for parts in product(("**", "*", "a", "b?"), repeat=size):
                for names in product(("a", "b1"), repeat=2):
                    for prefix in (False, True):
                        self.assertEqual(_match("/".join(parts), "/".join(names), prefix=prefix),
                                         reference(parts, names, prefix), (parts, names, prefix))

    def test_add_remove_preview_verify_and_impact(self):
        data = self.root / "data"
        data.mkdir()
        (data / "a.csv").write_text("a", encoding="utf-8")
        workflow = self.workflow({"build": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('ok')"],
            "input_globs": ["data/**/*.csv"], "outputs": ["out"], "cache": True,
        }})
        first = run_workflow(workflow)
        self.assertEqual(first["status"], "succeeded", first)
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        (data / "nested").mkdir()
        (data / "nested/b.csv").write_text("b", encoding="utf-8")
        verification = verify_run(first["id"], self.root, inputs=True)
        self.assertEqual(verification["status"], "changed")
        self.assertEqual(verification["input_glob_changes"][0]["added"], ["data/nested/b.csv"])
        self.assertIn("added", [item["status"] for item in verification["inputs"]])
        self.assertEqual(preview_workflow(workflow)[0]["status"], "execute")
        impact = analyze_impact(workflow, ["data/nested/b.csv", "data/deleted.csv"])
        self.assertEqual(impact["tasks"][0]["inputs"], ["data/nested/b.csv", "data/deleted.csv"])
        second = run_workflow(workflow)
        self.assertEqual(second["tasks"][0]["status"], "succeeded")
        (data / "a.csv").unlink()
        self.assertEqual(verify_run(second["id"], self.root, inputs=True)["input_glob_changes"][0]["removed"], ["data/a.csv"])
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")

    def test_generated_inputs_require_dependency_and_doctor_recognizes_them(self):
        tasks = {"produce": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('data').mkdir(exist_ok=True); Path('data/a.csv').write_text('a')"],
                             "outputs": ["data/a.csv"]},
                 "consume": {"argv": [sys.executable, "-c", "pass"], "input_globs": ["data/*.csv"]}}
        with self.assertRaisesRegex(WorkflowError, "depender"):
            self.workflow(tasks)
        tasks["consume"]["depends_on"] = ["produce"]
        workflow = self.workflow(tasks)
        doctor = inspect_prerequisites(workflow)
        self.assertEqual(doctor["status"], "ready")
        self.assertEqual(doctor["tasks"][1]["inputs"][0]["status"], "generated")
        self.assertEqual(run_workflow(workflow, jobs=2)["status"], "succeeded")
        tasks["produce"]["input_globs"] = ["data/*.csv"]
        with self.assertRaisesRegex(WorkflowError, "depender"):
            self.workflow(tasks)

    def test_empty_matches_and_symlink_safety(self):
        workflow = self.workflow({"a": {"argv": [sys.executable], "input_globs": ["data/*.csv"]}})
        self.assertEqual(expand_patterns(workflow, ["data/*.csv"]), ())
        (self.root / "data" / "nested").mkdir(parents=True)
        (self.root / "data/nested/ignored.csv").write_text("ignored")
        self.assertEqual(expand_patterns(workflow, ["data/*.csv"]), ())
        symlink(self.root / "data/link.csv", self.root.parent / "outside.csv")
        with self.assertRaises(WorkflowError):
            expand_patterns(workflow, ["data/*.csv"])

    def test_new_matching_file_during_execution_prevents_caching(self):
        workflow = self.workflow({"a": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('new.csv').write_text('x'); Path('out').write_text('ok')"],
            "input_globs": ["*.csv"], "outputs": ["out"], "cache": True,
        }})
        result = run_workflow(workflow)
        self.assertEqual(result["status"], "failed")
        self.assertIn("glob_inputs", result["tasks"][0]["snapshot_changes"])
        self.assertFalse(list((self.root / ".runledger/cache").glob("*.json")))

    def test_glob_alias_cannot_read_another_tasks_output_without_dependency(self):
        (self.root / "out").write_text("existing", encoding="utf-8")
        symlink(self.root / "alias.csv", self.root / "out")
        workflow = self.workflow({
            "producer": {"argv": [sys.executable, "-c", "pass"], "outputs": ["out"]},
            "consumer": {"argv": [sys.executable, "-c", "pass"], "input_globs": ["*.csv"]},
        })
        result = run_workflow(workflow, ["consumer"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("depender de producer", result["tasks"][0]["error"])

    def test_dangling_glob_alias_still_requires_its_output_producer(self):
        symlink(self.root / "alias.csv", self.root / "future-output")
        tasks = {
            "producer": {"argv": [sys.executable, "-c", "open('future-output','w').write('ok')"],
                         "outputs": ["future-output"]},
            "consumer": {"argv": [sys.executable, "-c", "pass"], "input_globs": ["*.csv"]},
        }
        workflow = self.workflow(tasks)
        result = run_workflow(workflow, ["consumer"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("depender de producer", result["tasks"][0]["error"])
        self.assertFalse((self.root / "future-output").exists())
        self.assertEqual(preview_workflow(workflow, ["consumer"])[0]["status"], "blocked")

        tasks["consumer"]["depends_on"] = ["producer"]
        workflow = self.workflow(tasks)
        result = run_workflow(workflow, ["consumer"])
        self.assertEqual(result["status"], "succeeded", result)
        self.assertIn("alias.csv", result["tasks"][1]["provenance"]["inputs"])

    def test_internal_state_and_symlink_directories_are_not_scanned(self):
        workflow = self.workflow({"a": {"argv": [sys.executable], "input_globs": ["**/*.csv"]}})
        for directory in (".git", ".runledger", "real"):
            (self.root / directory).mkdir()
            (self.root / directory / "file.csv").write_text("x", encoding="utf-8")
        symlink(self.root / "alias", self.root / "real", target_is_directory=True)
        self.assertEqual(expand_patterns(workflow, ["**/*.csv"]), ("real/file.csv",))
        self.assertFalse(matches_pattern("**/*.csv", ".runledger/file.csv"))

    def test_excludes_apply_only_to_globs_and_are_respected_everywhere(self):
        data = self.root / "data"
        (data / "tmp").mkdir(parents=True)
        (data / "a.csv").write_text("a", encoding="utf-8")
        (data / "tmp" / "keep.csv").write_text("keep", encoding="utf-8")
        workflow = self.workflow({"build": {
            "argv": [sys.executable, "-c", "open('out','w').write('ok')"], "outputs": ["out"], "cache": True,
            "inputs": ["data/tmp/keep.csv"], "input_globs": ["data/**/*.csv"],
            "input_excludes": ["data/tmp/**"],
        }})
        self.assertEqual(expand_patterns(workflow, ["data/**/*.csv"], ["data/tmp/**"]), ("data/a.csv",))
        first = run_workflow(workflow)
        (data / "tmp/new.csv").write_text("new", encoding="utf-8")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "cached")
        self.assertEqual(verify_run(first["id"], self.root, inputs=True)["status"], "verified")
        impact = analyze_impact(workflow, ["data/tmp/new.csv", "data/tmp/keep.csv"])
        self.assertEqual(impact["tasks"][0]["inputs"], ["data/tmp/keep.csv"])
        self.assertEqual(impact["unmatched"], ["data/tmp/new.csv"])
        (data / "tmp/keep.csv").write_text("changed", encoding="utf-8")
        self.assertEqual(run_workflow(workflow)["tasks"][0]["status"], "succeeded")

    def test_excluded_outputs_do_not_require_dependencies(self):
        tasks = {"produce": {"argv": [sys.executable], "outputs": ["data/tmp.csv"]},
                 "consume": {"argv": [sys.executable], "input_globs": ["data/*.csv"],
                             "input_excludes": ["data/tmp.csv"]}}
        self.workflow(tasks)
        for excludes in (["../bad"], ["x", "x"]):
            tasks["consume"]["input_excludes"] = excludes
            with self.assertRaises(WorkflowError):
                self.workflow(tasks)
        tasks["consume"] = {"argv": [sys.executable], "input_excludes": ["data/tmp.csv"]}
        with self.assertRaises(WorkflowError):
            self.workflow(tasks)
