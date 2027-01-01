import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.storage import show_run
from runledger.watch import watch_snapshot, watch_workflow


class WatchTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.manifest = self.root / "workflow.json"
        self.config = {"tasks": {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('out').write_text('built')"],
                      "input_globs": ["data/*.csv"], "input_excludes": ["data/draft.csv"], "outputs": ["out"], "cache": True},
            "report": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('report').write_text('done')"],
                       "depends_on": ["build"], "inputs": ["out"], "outputs": ["report"], "cache": True},
            "other": {"argv": [sys.executable, "-c", "pass"], "inputs": ["other.txt"]},
        }}
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        (self.root / "data").mkdir()
        (self.root / "data/a.csv").write_text("one", encoding="utf-8")
        (self.root / "other.txt").write_text("other", encoding="utf-8")

    def start_watch(self, targets=None, **options):
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.errors = []

        def watch():
            try:
                watch_workflow(self.manifest, targets, interval=0.03, debounce=0.06, stop=self.stop,
                               on_event=self.events.put, **options)
            except BaseException as exc:
                self.errors.append(exc)

        self.thread = threading.Thread(target=watch)
        self.thread.start()

        def finish():
            self.stop.set()
            self.thread.join(timeout=8)
            self.assertFalse(self.thread.is_alive())
            self.assertEqual(self.errors, [])

        self.addCleanup(finish)

    def event(self, kind, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                event = self.events.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if event["event"] == kind:
                return event
        self.fail(f"No event {kind}; errors {self.errors}")

    def test_scoped_globs_debounce_and_generated_outputs(self):
        self.start_watch(["report"])
        first = self.event("watch_run_finished")
        self.assertEqual(first["status"], "succeeded")
        (self.root / "data/draft.csv").write_text("ignored", encoding="utf-8")
        (self.root / "other.txt").write_text("ignored", encoding="utf-8")
        time.sleep(0.2)
        self.assertTrue(self.events.empty())
        (self.root / "data/b.csv").write_text("two", encoding="utf-8")
        (self.root / "data/a.csv").write_text("changed", encoding="utf-8")
        started = self.event("watch_run_started")
        self.assertEqual(started["paths"], ["data/a.csv", "data/b.csv"])
        self.assertEqual(started["targets"], ["build", "report"])
        finished = self.event("watch_run_finished")
        self.assertEqual(show_run(finished["run_id"], self.root)["status"], "succeeded")
        time.sleep(0.2)
        self.assertTrue(self.events.empty())
        snapshot = watch_snapshot(load_workflow(self.manifest), ["report"])
        self.assertNotIn("out", snapshot)
        self.assertNotIn("report", snapshot)

    def test_invalid_manifest_recovers_and_reruns(self):
        self.start_watch(["report"])
        self.event("watch_run_finished")
        self.manifest.write_text("{", encoding="utf-8")
        self.event("watch_error")
        self.config["tasks"]["build"]["timeout"] = 10
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        started = self.event("watch_run_started")
        self.assertIn("workflow.json", started["paths"])
        self.assertEqual(self.event("watch_run_finished")["status"], "succeeded")

    def test_invalid_manifest_at_start_waits_for_a_fix(self):
        original = self.manifest.read_bytes()
        self.manifest.write_text("{", encoding="utf-8")
        self.start_watch(["report"])
        self.assertTrue(self.event("watch_error")["error"])
        time.sleep(0.15)
        self.assertTrue(self.events.empty())
        self.manifest.write_bytes(original)
        self.assertEqual(self.event("watch_run_started")["targets"], ["report"])
        self.assertEqual(self.event("watch_run_finished")["status"], "succeeded")

    def test_missing_manifest_and_unknown_initial_target_fail_immediately(self):
        with self.assertRaises(WorkflowError):
            watch_workflow(self.root / "missing.json")
        with self.assertRaises(WorkflowError):
            watch_workflow(self.manifest, ["missing"])

    def test_initial_event_lists_default_and_explicit_targets(self):
        for targets, expected in ((None, list(self.config["tasks"])), (["report"], ["report"])):
            with self.subTest(targets=targets):
                stop = threading.Event()
                events = []

                def receive(event):
                    events.append(event)
                    if event["event"] == "watch_run_finished":
                        stop.set()

                watch_workflow(self.manifest, targets, stop=stop, on_event=receive)
                self.assertEqual(events[0]["event"], "watch_run_started")
                self.assertEqual(events[0]["targets"], expected)
                self.assertEqual(events[1]["status"], "succeeded")

    def test_restoring_identical_manifest_retries_after_error(self):
        original = self.manifest.read_bytes()
        self.start_watch(["report"], use_cache=False)
        first = self.event("watch_run_finished")
        self.manifest.write_text("{", encoding="utf-8")
        self.event("watch_error")
        self.manifest.write_bytes(original)
        started = self.event("watch_run_started")
        self.assertEqual(started["targets"], ["report"])
        self.assertEqual(started["paths"], [])
        second = self.event("watch_run_finished")
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(second["status"], "succeeded")

    def test_invalid_options_and_cli(self):
        for options in ({"interval": 0}, {"interval": float("nan")}, {"debounce": -1}, {"jobs": 0},
                        {"run_timeout": 0}, {"run_timeout": float("inf")}, {"restore": True, "use_cache": False}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                watch_workflow(self.manifest, **options)
        cli = subprocess.run([sys.executable, "-m", "runledger", "watch", str(self.manifest), "--interval", "0"],
                             capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 2)
        cli = subprocess.run([sys.executable, "-m", "runledger", "watch", str(self.manifest), "--run-timeout", "nan"],
                             capture_output=True, timeout=10)
        self.assertEqual(cli.returncode, 2)

    def test_cli_json_stream_reports_changes_and_recovers_from_invalid_manifest(self):
        process = subprocess.Popen(
            [sys.executable, "-m", "runledger", "watch", str(self.manifest), "report",
             "--interval", "0.05", "--debounce", "0", "--json"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        lines = queue.Queue()
        def read_lines():
            for line in process.stdout:
                lines.put(line)

        reader = threading.Thread(target=read_lines, daemon=True)
        reader.start()

        def receive(kind):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    event = json.loads(lines.get(timeout=max(0.01, deadline - time.monotonic())))
                except queue.Empty:
                    break
                self.assertEqual(event["schema_version"], 1)
                if event["event"] == kind:
                    return event
            self.fail(f"No event {kind}; process exit {process.poll()}")

        try:
            receive("watch_run_started")
            first = receive("watch_run_finished")
            self.assertEqual(first["status"], "succeeded")
            self.manifest.write_text("{", encoding="utf-8")
            self.assertTrue(receive("watch_error")["error"])
            self.config["tasks"]["build"]["timeout"] = 10
            self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
            receive("watch_run_started")
            second = receive("watch_run_finished")
            self.assertEqual(second["status"], "succeeded")
            self.assertNotEqual(first["run_id"], second["run_id"])
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=3)
            process.stdout.close()
            process.stderr.close()

    def test_snapshot_detects_retargeted_links_with_identical_contents(self):
        for name in ("first", "second"):
            (self.root / name).write_text("same", encoding="utf-8")
        link = self.root / "current"
        try:
            link.symlink_to("first")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.config["tasks"] = {"build": {"argv": [sys.executable, "-c", "pass"], "inputs": ["current"]}}
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        workflow = load_workflow(self.manifest)
        before = watch_snapshot(workflow)
        link.unlink()
        link.symlink_to("second")
        self.assertNotEqual(before, watch_snapshot(workflow))

    def test_watch_reruns_explicit_and_glob_inputs_after_link_retarget(self):
        for name in ("first", "second"):
            (self.root / name).write_text("same", encoding="utf-8")
        link = self.root / "current"
        try:
            link.symlink_to("first")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        for field in ("inputs", "input_globs"):
            with self.subTest(field=field):
                self.config["tasks"] = {"build": {
                    "argv": [sys.executable, "-c",
                             "import os; from pathlib import Path; Path('out').write_text(os.readlink('current'))"],
                    field: ["current"], "outputs": ["out"], "cache": True}}
                self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
                stop = threading.Event()
                starts, finishes = [], []

                def receive(event):
                    if event["event"] == "watch_run_started":
                        starts.append(event["paths"])
                    if event["event"] == "watch_run_finished":
                        finishes.append(event)
                        if len(finishes) == 1:
                            link.unlink()
                            link.symlink_to("second")
                        else:
                            stop.set()

                timer = threading.Timer(8, stop.set)
                timer.start()
                try:
                    watch_workflow(self.manifest, interval=0.03, debounce=0, stop=stop, on_event=receive)
                finally:
                    timer.cancel()
                self.assertEqual(starts, [[], ["current"]])
                self.assertEqual([event["status"] for event in finishes], ["succeeded", "succeeded"])
                last = show_run(finishes[-1]["run_id"], self.root)
                self.assertEqual(last["tasks"][0]["status"], "succeeded")
                self.assertEqual((self.root / "out").read_text(encoding="utf-8"), "second")
                link.unlink()
                link.symlink_to("first")

    def test_change_during_run_is_not_lost(self):
        stop = threading.Event()
        finished = []

        def receive(event):
            if event["event"] == "watch_run_started" and not event["paths"]:
                (self.root / "data/a.csv").write_text("changed during run", encoding="utf-8")
            if event["event"] == "watch_run_finished":
                finished.append(event)
                if len(finished) == 2:
                    stop.set()

        timer = threading.Timer(8, stop.set)
        timer.start()
        try:
            watch_workflow(self.manifest, ["report"], interval=0.03, debounce=0, stop=stop, on_event=receive)
        finally:
            timer.cancel()
        self.assertEqual(len(finished), 2)

    def test_stop_interrupts_an_active_task_and_records_the_run(self):
        self.config["tasks"] = {"slow": {"argv": [sys.executable, "-c",
            "from pathlib import Path; import time; Path('started').touch(); time.sleep(30)"]}}
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        self.start_watch()
        self.event("watch_run_started")
        deadline = time.monotonic() + 8
        while not (self.root / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue((self.root / "started").exists())
        self.stop.set()
        finished = self.event("watch_run_finished", timeout=6)
        self.assertEqual(finished["status"], "interrupted")
        record = show_run(finished["run_id"], self.root)
        self.assertEqual(record["interruption"], "cancel_requested")
        self.assertEqual(record["tasks"][0]["status"], "interrupted")
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())

    def test_watch_respects_cache_restore_and_continuation_options(self):
        workflow = load_workflow(self.manifest)
        initial = run_workflow(workflow, ["report"])
        (self.root / "out").unlink()
        self.start_watch(["report"], restore=True)
        finished = self.event("watch_run_finished")
        restored = show_run(finished["run_id"], self.root)
        self.assertEqual(restored["tasks"][0]["status"], "restored")
        self.assertEqual(restored["tasks"][1]["status"], "cached")
        self.stop.set()
        self.thread.join(timeout=3)
        self.start_watch(["report"], use_cache=False)
        fresh = show_run(self.event("watch_run_finished")["run_id"], self.root)
        self.assertEqual([task["status"] for task in fresh["tasks"]], ["succeeded", "succeeded"])
        self.assertFalse(fresh["options"]["use_cache"])
        self.assertEqual(initial["status"], "succeeded")

    def test_watch_timeout_and_keep_going_apply_to_each_run(self):
        self.config["tasks"] = {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]},
            "independent": {"argv": [sys.executable, "-c", "open('done', 'w').close()"]},
            "slow": {"argv": [sys.executable, "-c", "import time; time.sleep(30)"]},
        }
        self.manifest.write_text(json.dumps(self.config), encoding="utf-8")
        self.start_watch(keep_going=True, run_timeout=3)
        record = show_run(self.event("watch_run_finished")["run_id"], self.root)
        self.assertEqual(record["status"], "interrupted")
        self.assertEqual(record["interruption"], "run_timeout")
        self.assertEqual([t["status"] for t in record["tasks"]], ["failed", "succeeded", "interrupted"])
        self.assertTrue((self.root / "done").exists())
