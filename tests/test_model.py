from link_support import symlink
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from runledger.model import WorkflowError, _windows_component_valid, load_workflow


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"

    def load(self, tasks):
        self.manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        return load_workflow(self.manifest)

    def test_orders_shared_dependencies_once(self):
        workflow = self.load({
            "finish": {"argv": ["finish"], "depends_on": ["left", "right"]},
            "left": {"argv": ["left"], "depends_on": ["start"]},
            "right": {"argv": ["right"], "depends_on": ["start"]},
            "start": {"argv": ["start"]},
        })
        self.assertEqual(workflow.plan(["finish"]), ["start", "left", "right", "finish"])
        self.assertEqual(workflow.plan(["right"]), ["start", "right"])

    def test_reserved_state_is_case_insensitive(self):
        for path in (".RUNLEDGER/lock", ".RunLedger/cache"):
            with self.subTest(path=path), self.assertRaisesRegex(WorkflowError, "reservada"):
                self.load({"a": {"argv": ["a"], "outputs": [path]}})

    def test_case_collisions_on_macos_and_windows(self):
        for platform in ("darwin", "win32"):
            with self.subTest(platform=platform), patch("runledger.model.sys.platform", platform):
                with self.assertRaisesRegex(WorkflowError, "duplicado"):
                    self.load({"Build": {"argv": ["a"]}, "build": {"argv": ["b"]}})
                with self.assertRaisesRegex(WorkflowError, "compartida"):
                    self.load({"a": {"argv": ["a"], "outputs": ["Result"]},
                               "b": {"argv": ["b"], "outputs": ["result"]}})
                with self.assertRaisesRegex(WorkflowError, "debe depender"):
                    self.load({"a": {"argv": ["a"], "outputs": ["Result"]},
                               "b": {"argv": ["b"], "inputs": ["result"]}})

    def test_windows_reserved_components(self):
        for value in ("CON", "nul.txt", "COM¹.log", "LPT9", "file:", "name.", "bad?"):
            with self.subTest(value=value):
                self.assertFalse(_windows_component_valid(value))
        self.assertTrue(_windows_component_valid(".config"))
        with patch("runledger.model.sys.platform", "win32"):
            with self.assertRaisesRegex(WorkflowError, "Windows"):
                self.load({"CON": {"argv": ["a"]}})
            with self.assertRaisesRegex(WorkflowError, "Windows"):
                self.load({"a": {"argv": ["a"], "outputs": ["build/NUL.txt"]}})

    def test_windows_rejects_case_collisions_in_task_environment(self):
        tasks = {"build": {"argv": ["build"], "env": {"Path": "first", "PATH": "second"}}}
        with patch("runledger.model.sys.platform", "win32"):
            with self.assertRaises(WorkflowError) as caught:
                self.load(tasks)
            self.assertEqual(caught.exception.code, "invalid_env")
            self.assertEqual(caught.exception.location, "/tasks/build/env")
            self.load({"build": {"argv": ["build"], "env": {"Path": "only"}}})
        with patch("runledger.model.sys.platform", "linux"):
            self.load(tasks)

    def test_deep_dependency_chain_does_not_use_python_recursion(self):
        tasks = {f"t{i}": {"argv": ["task"], "depends_on": [f"t{i-1}"] if i else []}
                 for i in range(1500)}
        workflow = self.load(tasks)
        self.assertEqual(len(workflow.plan(["t1499"])), 1500)
        self.assertEqual(workflow.plan(["t1499"])[0], "t0")

    def test_rejects_cycles_and_missing_dependencies(self):
        with self.assertRaisesRegex(WorkflowError, "circular"):
            self.load({
                "one": {"argv": ["one"], "depends_on": ["two"]},
                "two": {"argv": ["two"], "depends_on": ["one"]},
            })
        with self.assertRaisesRegex(WorkflowError, "desconocida"):
            self.load({"one": {"argv": ["one"], "depends_on": ["missing"]}})

    def test_rejects_unsafe_paths(self):
        for path in ("../outside", "/tmp/file", ".runledger/state", "a/../b", "a\\b",
                     "a//b", "a/", "C:relative", "a/line\nbreak", "a/\x00b"):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                self.load({"one": {"argv": ["one"], "inputs": [path]}})

    def test_non_normalized_outputs_cannot_bypass_glob_dependency_checks(self):
        with self.assertRaises(WorkflowError) as caught:
            self.load({
                "build": {"argv": ["build"], "outputs": ["out//result.txt"]},
                "report": {"argv": ["report"], "input_globs": ["out/*.txt"]},
            })
        self.assertEqual(caught.exception.code, "unsafe_path")
        self.assertEqual(caught.exception.location, "/tasks/build/outputs/0")

    def test_rejects_symlink_escape(self):
        with tempfile.TemporaryDirectory() as external:
            symlink(self.root / "link", external, target_is_directory=True)
            with self.assertRaisesRegex(WorkflowError, "sale"):
                self.load({"one": {"argv": ["one"], "outputs": ["link/file"]}})

    def test_rejects_links_to_internal_state_and_loops(self):
        (self.root / ".runledger").mkdir()
        symlink(self.root / "state-link", self.root / ".runledger", target_is_directory=True)
        symlink(self.root / "loop", "loop")
        for path in ("state-link/file", "loop", "loop/file"):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                self.load({"one": {"argv": ["one"], "outputs": [path]}})

    def test_missing_nested_output_is_allowed(self):
        workflow = self.load({"build": {"argv": ["build"], "outputs": ["new/nested/result"]}})
        self.assertEqual(workflow.path("new/nested/result"), self.root.resolve() / "new/nested/result")

    def test_rejects_output_files_that_are_parents_of_other_outputs(self):
        for tasks, location in (
            ({"a": {"argv": ["a"], "outputs": ["build"]},
              "b": {"argv": ["b"], "outputs": ["build/result"]}}, "/tasks/b/outputs/0"),
            ({"b": {"argv": ["b"], "outputs": ["build/result"]},
              "a": {"argv": ["a"], "outputs": ["build"]}}, "/tasks/b/outputs/0"),
            ({"a": {"argv": ["a"], "outputs": ["build/result", "build"]}}, "/tasks/a/outputs/0"),
        ):
            with self.subTest(tasks=tasks), self.assertRaises(WorkflowError) as caught:
                self.load(tasks)
            self.assertEqual(caught.exception.code, "output_path_conflict")
            self.assertEqual(caught.exception.location, location)
        with patch("runledger.model.sys.platform", "darwin"):
            with self.assertRaises(WorkflowError) as caught:
                self.load({"a": {"argv": ["a"], "outputs": ["Build", "build/result"]}})
            self.assertEqual(caught.exception.code, "output_path_conflict")

    def test_dangling_link_outside_project_is_rejected(self):
        with tempfile.TemporaryDirectory() as external:
            symlink(self.root / "dangling", Path(external) / "missing", target_is_directory=True)
            with self.assertRaisesRegex(WorkflowError, "sale"):
                self.load({"build": {"argv": ["build"], "outputs": ["dangling/result"]}})

    def test_requires_dependency_for_generated_input(self):
        tasks = {
            "build": {"argv": ["build"], "outputs": ["artifact"]},
            "read": {"argv": ["read"], "inputs": ["artifact"]},
        }
        with self.assertRaisesRegex(WorkflowError, "debe depender"):
            self.load(tasks)
        tasks["read"]["depends_on"] = ["build"]
        self.assertEqual(self.load(tasks).plan(["read"]), ["build", "read"])

    def test_rejects_shared_output_and_invalid_cache(self):
        with self.assertRaisesRegex(WorkflowError, "compartida"):
            self.load({
                "a": {"argv": ["a"], "outputs": ["x"]},
                "b": {"argv": ["b"], "outputs": ["x"]},
            })
        with self.assertRaisesRegex(WorkflowError, "cache"):
            self.load({"a": {"argv": ["a"], "cache": True}})

    def test_rejects_duplicate_json_keys(self):
        self.manifest.write_text('{"tasks":{"a":{"argv":["a"],"argv":["b"]}}}')
        with self.assertRaisesRegex(WorkflowError, "duplicada"):
            load_workflow(self.manifest)

    def test_rejects_invalid_fields_and_timeout(self):
        for fields in ({"argv": []}, {"argv": ["a"], "unknown": 1},
                       {"argv": ["a"], "timeout": -1}, {"argv": ["a"], "env": {"A=B": "c"}}):
            with self.subTest(fields=fields), self.assertRaises(WorkflowError):
                self.load({"a": fields})

    def test_validates_retry_count(self):
        for value in (True, False, -1, 11, 1.5, "2", None):
            with self.subTest(value=value), self.assertRaises(WorkflowError) as raised:
                self.load({"a": {"argv": ["a"], "retries": value}})
            self.assertEqual(raised.exception.code, "invalid_retries")
            self.assertEqual(raised.exception.location, "/tasks/a/retries")
        for value in (0, 1, 10, 2.0):
            with self.subTest(value=value):
                self.assertEqual(self.load({"a": {"argv": ["a"], "retries": value}}).tasks["a"].retries, value)

    def test_validates_resources(self):
        for value in (None, "db", ["db", "db"], ["bad name"], ["../db"], [1]):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                self.load({"a": {"argv": ["a"], "resources": value}})
        task = self.load({"a": {"argv": ["a"], "resources": ["network", "db"]}}).tasks["a"]
        self.assertEqual(task.resources, ("db", "network"))

    def test_validates_total_timeout(self):
        for value in (True, 0, -1, "1", float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(WorkflowError) as raised:
                self.load({"a": {"argv": ["a"], "total_timeout": value}})
            self.assertEqual(raised.exception.code, "invalid_total_timeout")
            self.assertEqual(raised.exception.location, "/tasks/a/total_timeout")
        for value in (None, 0.25, 30):
            with self.subTest(value=value):
                self.assertEqual(self.load({"a": {"argv": ["a"], "total_timeout": value}}).tasks["a"].total_timeout, value)

    def test_validates_retry_delay(self):
        for value in (True, -1, 3601, "1", None, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(WorkflowError) as raised:
                self.load({"a": {"argv": ["a"], "retry_delay": value}})
            self.assertEqual(raised.exception.code, "invalid_retry_delay")
            self.assertEqual(raised.exception.location, "/tasks/a/retry_delay")
        for value in (0, 0.25, 3600):
            with self.subTest(value=value):
                self.assertEqual(self.load({"a": {"argv": ["a"], "retry_delay": value}}).tasks["a"].retry_delay, value)

    def test_validates_retry_codes(self):
        for value in (None, True, "7", [0], [1, 1.0], [True], [1.5], [2 ** 32], [[]]):
            with self.subTest(value=value), self.assertRaises(WorkflowError) as raised:
                self.load({"a": {"argv": ["a"], "retry_codes": value}})
            self.assertEqual(raised.exception.code, "invalid_retry_codes")
            self.assertEqual(raised.exception.location, "/tasks/a/retry_codes")
        task = self.load({"a": {"argv": ["a"], "retry_codes": [7, -1, 2.0]}}).tasks["a"]
        self.assertEqual(task.retry_codes, (-1, 2, 7))
        self.assertEqual(self.load({"a": {"argv": ["a"], "retry_codes": []}}).tasks["a"].retry_codes, ())


if __name__ == "__main__":
    unittest.main()
