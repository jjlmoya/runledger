import json
import subprocess
import sys
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path
from threading import Event

from runledger.control import cancel_run
from runledger.engine import run_workflow
from runledger.events import make_event
from runledger.model import load_workflow
from runledger.watch import watch_workflow

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


def schema():
    return json.loads(files("runledger").joinpath("workflow.schema.json").read_text(encoding="utf-8"))


def event_schema():
    return json.loads(files("runledger").joinpath("events.schema.json").read_text(encoding="utf-8"))


class SchemaTests(unittest.TestCase):
    @unittest.skipIf(Draft202012Validator is None, "Install the test extra to validate the schema")
    def test_required_input_globs_schema(self):
        validator = Draft202012Validator(schema())
        task = {"argv": ["python"], "require_input_globs": True}
        self.assertFalse(validator.is_valid({"tasks": {"a": task}}))
        self.assertFalse(validator.is_valid({"tasks": {"a": {**task, "input_globs": []}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {**task, "input_globs": ["*.csv"]}}}))
        self.assertFalse(validator.is_valid({"tasks": {"a": {**task, "require_input_globs": 1}}}))

    def test_watch_schema_cli_returns_packaged_schema(self):
        document = json.loads(files("runledger").joinpath("watch.schema.json").read_text(encoding="utf-8"))
        result = subprocess.run([sys.executable, "-m", "runledger", "schema", "--watch"],
                                capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), document)
        conflict = subprocess.run([sys.executable, "-m", "runledger", "schema", "--watch", "--events"],
                                  capture_output=True)
        self.assertEqual(conflict.returncode, 2)

    @unittest.skipIf(Draft202012Validator is None, "Instala el extra test para validar el esquema")
    def test_watch_schema_validates_real_events_and_rejects_invalid_events(self):
        document = json.loads(files("runledger").joinpath("watch.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(document)
        validator = Draft202012Validator(document)
        events = []
        stop = Event()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workflow.json"
            path.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"]}}}))

            def receive(event):
                events.append(event)
                if event["event"] == "watch_run_finished":
                    path.write_text("{", encoding="utf-8")
                elif event["event"] == "watch_error":
                    stop.set()

            watch_workflow(path, interval=0.01, debounce=0, stop=stop, on_event=receive)
        self.assertEqual([event["event"] for event in events],
                         ["watch_run_started", "watch_run_finished", "watch_error"])
        for event in events:
            validator.validate(event)
        for invalid in ({**events[0], "schema_version": 2}, {**events[1], "status": "running"},
                        {**events[2], "extra": True}, {"event": "watch_error", "error": "x"}):
            self.assertFalse(validator.is_valid(invalid))

    def test_event_schema_cli_returns_packaged_schema(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "schema", "--events"],
                                capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), event_schema())

    @unittest.skipIf(Draft202012Validator is None, "Instala el extra test para validar el esquema")
    def test_event_schema_validates_real_lifecycle_and_rejects_invalid_events(self):
        document = event_schema()
        Draft202012Validator.check_schema(document)
        validator = Draft202012Validator(document)
        events = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "workflow.json"
            path.write_text(json.dumps({"tasks": {
                "ok": {"argv": [sys.executable, "-c", "open('out','w').write('ok')"],
                       "outputs": ["out"], "cache": True},
                "fail": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
                "blocked": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
            }}), encoding="utf-8")
            workflow = load_workflow(path)
            run_workflow(workflow, ["ok"], on_event=events.append)
            run_workflow(workflow, ["ok"], on_event=events.append)
            run_workflow(workflow, jobs=2, keep_going=True, on_event=events.append)

            def cancel(event):
                events.append(event)
                if event["event"] == "task_started":
                    cancel_run(event["run_id"], root)

            run_workflow(workflow, ["ok"], on_event=cancel)
        events.append(make_event("run_skipped", None, status="no_tasks"))
        self.assertEqual({e["event"] for e in events},
                         {"run_started", "task_started", "task_finished", "run_finished", "run_skipped"})
        for event in events:
            with self.subTest(event=event):
                self.assertEqual(list(validator.iter_errors(event)), [])
        started = events[0]
        for invalid in (
            {**started, "schema_version": 2}, {**started, "run_id": None},
            {**started, "event": "unknown"}, {**started, "jobs": 0},
            {**started, "tasks": ["invalid name"]}, {**started, "secret": "unexpected"},
            {**started, "timestamp": "2026-01-01T00:00:00+02:00"},
            {key: value for key, value in started.items() if key != "timestamp"},
            make_event("task_finished", "a" * 32, task="ok", status="running", elapsed_seconds=0, returncode=0),
            make_event("run_skipped", "a" * 32, status="no_tasks"),
        ):
            with self.subTest(invalid=invalid):
                self.assertFalse(validator.is_valid(invalid))

    def test_cli_returns_packaged_schema(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "schema"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), schema())

    @unittest.skipIf(Draft202012Validator is None, "Instala el extra test para validar el esquema")
    def test_workflow_schema_matches_pattern_syntax(self):
        from runledger.patterns import valid_pattern

        validator = Draft202012Validator(schema())
        for pattern in ("data/**/*.csv", "**", "a/*/b", "a/**/b", "a/*", "x[ab]",
                        "", "../*", "a/./b", "a//b", "a/", "C:relative", "a\\b", "a\0b",
                        ".GIT/**", "a/.Runledger/x", "a**b", "a/***", "a/**x"):
            for field in ("input_globs", "input_excludes"):
                with self.subTest(pattern=pattern, field=field):
                    task = {"argv": ["x"], "input_globs": ["**"], field: [pattern]}
                    self.assertEqual(validator.is_valid({"tasks": {"a": task}}), valid_pattern(pattern))
        for task in ({"argv": ["x"], "input_excludes": ["tmp/**"]},
                     {"argv": ["x"], "input_globs": [], "input_excludes": ["tmp/**"]}):
            self.assertFalse(validator.is_valid({"tasks": {"a": task}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "input_excludes": []}}}))
        for field in ("inputs", "outputs", "cwd"):
            value = ".Runledger/file" if field == "cwd" else [".Runledger/file"]
            self.assertFalse(validator.is_valid({"tasks": {"a": {"argv": ["x"], field: value}}}))

    @unittest.skipIf(Draft202012Validator is None, "Instala el extra test para validar el esquema")
    def test_schema_and_structural_constraints(self):
        document = schema()
        Draft202012Validator.check_schema(document)
        validator = Draft202012Validator(document)
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["echo", "x", "x"]}}}))
        self.assertTrue(validator.is_valid({"$schema": "./workflow.schema.json", "tasks": {"a": {"argv": ["x"]}}}))
        for reference in (None, "", 42, "bad\nreference"):
            with self.subTest(reference=reference):
                self.assertFalse(validator.is_valid({"$schema": reference, "tasks": {"a": {"argv": ["x"]}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "retries": 2, "retry_delay": 0.5}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "resources": ["db", "network"]}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "pass_env": ["API_TOKEN"]}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "total_timeout": 0.5}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "retry_codes": [7, -1]}}}))
        self.assertTrue(validator.is_valid({"tasks": {"a": {"argv": ["x"], "cwd": ".", "outputs": ["out/result"]}}}))
        for field in ("inputs", "outputs", "cwd"):
            for path in ("a//b", "a/", "a/./b", "a/../b", "C:relative", "a\\b", "a/line\nbreak"):
                value = path if field == "cwd" else [path]
                with self.subTest(field=field, path=path):
                    self.assertFalse(validator.is_valid({"tasks": {"a": {"argv": ["x"], field: value}}}))
        for invalid in (
            {}, {"tasks": {}}, {"tasks": {"a": {"argv": []}}},
            {"tasks": {"a": {"argv": ["x"], "cache": True}}},
            {"tasks": {"a": {"argv": ["x"], "outputs": ["x", "x"]}}},
            {"tasks": {"a": {"argv": ["x"], "env": {"A=B": "x"}}}},
            {"tasks": {"a": {"argv": ["x"], "timeout": 0}}},
            {"tasks": {"a": {"argv": ["x"], "timeout": 10 ** 400}}},
            {"tasks": {"a": {"argv": ["x"], "total_timeout": 0}}},
            {"tasks": {"a": {"argv": ["x"], "resources": ["db", "db"]}}},
            {"tasks": {"a": {"argv": ["x"], "resources": ["bad name"]}}},
            {"tasks": {"a": {"argv": ["x"], "pass_env": ["BAD=NAME"]}}},
            {"tasks": {"a": {"argv": ["x"], "pass_env": ["TOKEN", "TOKEN"]}}},
            {"tasks": {"a": {"argv": ["x"], "retries": 11}}},
            {"tasks": {"a": {"argv": ["x"], "retry_delay": -1}}},
            {"tasks": {"a": {"argv": ["x"], "retry_delay": 3601}}},
            {"tasks": {"a": {"argv": ["x"], "retry_codes": [0]}}},
            {"tasks": {"a": {"argv": ["x"], "retry_codes": [7, 7]}}},
            {"tasks": {"a": {"argv": ["x"], "unexpected": True}}},
        ):
            with self.subTest(invalid=invalid):
                self.assertFalse(validator.is_valid(invalid))


if __name__ == "__main__":
    unittest.main()
