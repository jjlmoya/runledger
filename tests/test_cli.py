import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from link_support import symlink


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "workflow.json"
        self.manifest.write_text(json.dumps({"tasks": {
            "hello": {"argv": [sys.executable, "-c", "print('hola')"]},
        }}))

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "runledger", *map(str, args)],
            capture_output=True, text=True, check=False,
        )

    def test_plan_run_history_and_show(self):
        plan = self.cli("plan", self.manifest, "--json")
        self.assertEqual(json.loads(plan.stdout), ["hello"])
        run = self.cli("run", self.manifest, "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        record = json.loads(run.stdout)
        history = self.cli("history", "--root", self.root, "--json")
        self.assertEqual(json.loads(history.stdout), [record])
        show = self.cli("show", record["id"][:8], "--root", self.root)
        self.assertEqual(json.loads(show.stdout), record)

    def test_logs_show_both_streams_or_one_selected_stream(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "hello": {"argv": [sys.executable, "-c",
                                "import sys; print('salida'); print('problema', file=sys.stderr)"]},
        }}), encoding="utf-8")
        run = json.loads(self.cli("run", self.manifest, "--json").stdout)
        both = self.cli("logs", run["id"][:8], "hello", "--root", self.root)
        self.assertEqual(both.returncode, 0, both.stderr)
        self.assertEqual(both.stdout, "--- hello: stdout ---\nsalida\n--- hello: stderr ---\nproblema\n")
        stderr = self.cli("logs", run["id"], "hello", "--stream", "stderr", "--root", self.root)
        self.assertEqual(stderr.returncode, 0, stderr.stderr)
        self.assertEqual(stderr.stdout, "problema\n")

    def test_logs_preserve_non_utf8_stream_bytes(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "binary": {"argv": [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff')"]},
        }}), encoding="utf-8")
        run = json.loads(self.cli("run", self.manifest, "--json").stdout)
        result = subprocess.run(
            [sys.executable, "-m", "runledger", "logs", run["id"], "binary",
             "--stream", "stdout", "--root", str(self.root)],
            capture_output=True, text=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"\xff")
        followed = subprocess.run(
            [sys.executable, "-m", "runledger", "logs", run["id"], "binary", "--stream", "stdout",
             "--follow", "--root", str(self.root)], capture_output=True, timeout=5,
        )
        self.assertEqual(followed.returncode, 0, followed.stderr)
        self.assertEqual(followed.stdout, b"\xff")
        self.assertEqual(self.cli("logs", run["id"], "binary", "--follow", "--root", self.root).returncode, 2)

    def test_logs_explain_cached_tasks_have_no_saved_streams(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c",
                                "from pathlib import Path; Path('out').write_text('ok'); print('build')"],
                      "outputs": ["out"], "cache": True},
        }}), encoding="utf-8")
        self.cli("run", self.manifest)
        cached = json.loads(self.cli("run", self.manifest, "--json").stdout)
        logs = self.cli("logs", cached["id"], "build", "--root", self.root)
        self.assertEqual(logs.returncode, 0, logs.stderr)
        self.assertIn("no guardó registros", logs.stdout)
        self.assertIn("cached", logs.stdout)

    def test_logs_reject_unknown_tasks_and_missing_streams(self):
        run = json.loads(self.cli("run", self.manifest, "--json").stdout)
        unknown = self.cli("logs", run["id"], "missing", "--root", self.root)
        self.assertEqual(unknown.returncode, 2)
        self.assertIn("Tarea desconocida", unknown.stderr)
        log = self.root / ".runledger" / "runs" / run["id"] / "hello.stdout"
        log.unlink()
        missing = self.cli("logs", run["id"], "hello", "--root", self.root)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("Falta el registro stdout", missing.stderr)

    def test_logs_reject_symlinked_streams(self):
        run = json.loads(self.cli("run", self.manifest, "--json").stdout)
        run_dir = self.root / ".runledger" / "runs" / run["id"]
        log = run_dir / "hello.stdout"
        log.unlink()
        secret = self.root / "private.txt"
        secret.write_text("privado", encoding="utf-8")
        symlink(log, secret)
        result = self.cli("logs", run["id"], "hello", "--root", self.root)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("enlace simbólico", result.stderr)

    def test_jobs_option_is_validated(self):
        result = self.cli("run", self.manifest, "--jobs", "2", "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["jobs"], 2)
        self.assertEqual(self.cli("run", self.manifest, "--jobs", "0").returncode, 2)

    def test_keep_going_reports_skipped_tasks(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(2)"]},
            "after": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
            "other": {"argv": [sys.executable, "-c", "pass"]},
        }}))
        result = self.cli("run", self.manifest, "--keep-going", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        tasks = {task["name"]: task for task in json.loads(result.stdout)["tasks"]}
        self.assertEqual(tasks["after"]["status"], "skipped")
        self.assertEqual(tasks["after"]["blocked_by"], ["fail"])
        self.assertEqual(tasks["other"]["status"], "succeeded")

    def test_prune_defaults_to_preview(self):
        result = self.cli("prune", "--root", self.root, "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"applied": False, "files": [], "bytes": 0})
        self.assertFalse((self.root / ".runledger").exists())

    def test_restore_option_recovers_output(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "cache": True}
        }}))
        self.assertEqual(self.cli("run", self.manifest).returncode, 0)
        (self.root / "out").unlink()
        result = self.cli("run", self.manifest, "--restore", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tasks"][0]["status"], "restored")
        self.assertEqual((self.root / "out").read_text(), "ok")
        self.assertEqual(self.cli("run", self.manifest, "--restore", "--no-cache").returncode, 2)

    def test_validate_returns_json_for_invalid_workflow(self):
        self.manifest.write_text('{"tasks": {}}')
        result = self.cli("validate", self.manifest, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["diagnostics"][0]["code"], "invalid_structure")
        self.assertFalse((self.root / ".runledger").exists())

    def test_explain_shows_cache_reason(self):
        result = self.cli("run", self.manifest, "--explain")
        self.assertEqual(result.returncode, 0)
        self.assertIn("caché: disabled", result.stdout)

    def test_verify_reports_no_outputs(self):
        record = json.loads(self.cli("run", self.manifest, "--json").stdout)
        result = self.cli("verify", record["id"], "--root", self.root, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "no_outputs")

    def test_verify_inputs_reports_changed_source(self):
        (self.root / "source").write_text("first")
        self.manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
            "inputs": ["source"], "outputs": ["out"],
        }}}))
        record = json.loads(self.cli("run", self.manifest, "--json").stdout)
        (self.root / "source").write_text("second")
        result = self.cli("verify", record["id"], "--root", self.root, "--inputs", "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["inputs"][0]["status"], "changed")
        text = self.cli("verify", record["id"], "--root", self.root, "--inputs")
        self.assertIn("Entrada build: source: changed", text.stdout)

    def test_invalid_target_has_usage_error(self):
        result = self.cli("plan", self.manifest, "missing")
        self.assertEqual(result.returncode, 2)
        self.assertIn("desconocida", result.stderr)

    def test_failed_task_exits_one(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
        }}))
        result = self.cli("run", self.manifest, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
