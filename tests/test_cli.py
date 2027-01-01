import json
import os
import shutil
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
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, "-m", "runledger", *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", env=env, check=False,
        )

    def test_unsupported_python_reports_required_version_before_loading_cli(self):
        result = subprocess.run(
            [sys.executable, "-c", "import sys; sys.version_info = (3, 10, 0); import runledger.cli"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("requires Python 3.11 or newer", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_json_is_utf8_even_with_ascii_stdout_encoding(self):
        self.manifest.write_text(json.dumps({"tasks": {"hello": {
            "argv": [sys.executable, "-c", "pass", "café 😀"],
        }}}), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "ascii"
        result = subprocess.run([sys.executable, "-m", "runledger", "run", str(self.manifest), "--json"],
                                capture_output=True, env=env, check=True)
        record = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(record["tasks"][0]["provenance"]["argv"][-1], "café 😀")
        self.assertIn("café 😀".encode("utf-8"), result.stdout)

    def test_plan_run_history_and_show(self):
        plan = self.cli("plan", self.manifest, "--json")
        self.assertEqual(json.loads(plan.stdout), ["hello"])
        run = self.cli("run", self.manifest, "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        record = json.loads(run.stdout)
        history = self.cli("history", "--root", self.root, "--json")
        self.assertEqual(json.loads(history.stdout), [record])
        filtered = self.cli("history", "--root", self.root, "--status", "succeeded", "--task", "hello", "--limit", "1", "--json")
        self.assertEqual(json.loads(filtered.stdout), [record])
        skipped = self.cli("history", "--root", self.root, "--offset", "1", "--json")
        self.assertEqual(json.loads(skipped.stdout), [])
        self.assertEqual(self.cli("history", "--root", self.root, "--limit", "0").returncode, 2)
        show = self.cli("show", record["id"][:8], "--root", self.root)
        self.assertEqual(json.loads(show.stdout), record)

    def test_english_run_summary_preserves_machine_output(self):
        self.manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "open('out','w').write('ok')"], "outputs": ["out"], "cache": True,
        }}}), encoding="utf-8")
        first = self.cli("run", self.manifest, "--language", "en", "--explain")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("build: succeeded", first.stdout)
        self.assertIn("Cache: No cached result", first.stdout)
        second = self.cli("run", self.manifest, "--language", "en", "--explain")
        self.assertIn("build: cached", second.stdout)
        self.assertIn("Cache: Reused verified result", second.stdout)
        skipped = self.cli("run", self.manifest, "--affected", "unrelated.txt", "--language", "en", "--explain")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertIn("No affected tasks", skipped.stdout)
        self.assertIn("No matching task: unrelated.txt", skipped.stdout)
        machine = self.cli("run", self.manifest, "--language", "en", "--json")
        self.assertEqual(json.loads(machine.stdout)["status"], "succeeded")

    def test_english_run_summary_explains_failures_and_blocked_tasks(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(7)"]},
            "report": {"argv": [sys.executable, "-c", "pass"], "depends_on": ["fail"]},
        }}), encoding="utf-8")
        result = self.cli("run", self.manifest, "--language", "en", "--keep-going")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Command failed", result.stdout)
        self.assertIn("Exit code: 7", result.stdout)
        self.assertIn("Blocked by: fail", result.stdout)

    def test_english_run_summary_identifies_missing_executable(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [str(self.root / "private-directory" / "missing-tool.exe")]},
        }}), encoding="utf-8")
        result = self.cli("run", self.manifest, "--language", "en")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Executable unavailable", result.stdout)
        self.assertIn("Executable: missing-tool.exe", result.stdout)
        self.assertNotIn("private-directory", result.stdout)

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

    def test_logs_select_one_retry_attempt_as_bytes(self):
        script = ("from pathlib import Path; import sys; p=Path('count'); first=not p.exists(); p.touch(); "
                  "sys.stdout.buffer.write(b'first\\xff' if first else b'second'); "
                  "sys.stderr.buffer.write(b'error' if first else b'ok'); sys.exit(7 if first else 0)")
        self.manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", script], "retries": 1,
        }}}))
        run = json.loads(self.cli("run", self.manifest, "--json").stdout)
        def logs(attempt, stream):
            return subprocess.run([sys.executable, "-m", "runledger", "logs", run["id"], "build",
                                   "--root", str(self.root), "--attempt", str(attempt), "--stream", stream],
                                  capture_output=True)
        self.assertEqual(logs(1, "stdout").stdout, b"first\xff")
        self.assertEqual(logs(2, "stdout").stdout, b"second")
        self.assertEqual(logs(1, "stderr").stdout, b"error")
        self.assertEqual(logs(2, "stderr").stdout, b"ok")
        self.assertEqual(logs(3, "stdout").returncode, 2)
        self.assertEqual(self.cli("logs", run["id"], "build", "--attempt", "1", "--follow",
                                  "--root", self.root).returncode, 2)
        output = self.root / ".runledger" / "runs" / run["id"] / "build.stdout"
        output.write_bytes(b"")
        self.assertEqual(logs(1, "stdout").returncode, 2)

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

    def test_run_affected_selects_downstream_and_required_dependencies(self):
        (self.root / "source").write_text("data")
        def command(name):
            return [sys.executable, "-c", f"from pathlib import Path; Path('{name}').touch()"]
        self.manifest.write_text(json.dumps({"tasks": {
            "setup": {"argv": command("setup.out"), "outputs": ["setup.out"]},
            "build": {"argv": command("build.out"), "depends_on": ["setup"],
                      "inputs": ["source"], "outputs": ["build.out"]},
            "report": {"argv": command("report.out"), "depends_on": ["build"], "outputs": ["report.out"]},
            "other": {"argv": command("other.out"), "outputs": ["other.out"]},
        }}))
        empty = self.cli("run", self.manifest, "--affected", "unrelated", "--json")
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(json.loads(empty.stdout)["status"], "no_tasks")
        self.assertFalse((self.root / ".runledger").exists())
        result = self.cli("run", self.manifest, "--affected", "source", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual([task["name"] for task in record["tasks"]], ["setup", "build", "report"])
        self.assertEqual([task["name"] for task in record["selection"]["impact"]["tasks"]], ["build", "report"])
        self.assertFalse((self.root / "other.out").exists())
        report = subprocess.run([sys.executable, "-m", "runledger", "report", record["id"],
                                 "--root", str(self.root), "--language", "es"], capture_output=True, text=True,
                                encoding="utf-8", check=True)
        self.assertIn("## Selección por cambios", report.stdout)
        self.assertIn("- source", report.stdout)
        limited = self.cli("run", self.manifest, "build", "--affected", "source", "--json")
        self.assertEqual([task["name"] for task in json.loads(limited.stdout)["tasks"]], ["setup", "build"])
        normal = self.cli("run", self.manifest, "build", "--json")
        normal_id = json.loads(normal.stdout)["id"]
        diff = self.cli("diff", record["id"], normal_id, "--root", self.root, "--json")
        self.assertIn("selection", json.loads(diff.stdout)["run_fields"])
        self.assertEqual(self.cli("run", self.manifest, "--affected", "../outside").returncode, 2)
        self.assertEqual(self.cli("run", self.manifest, "--affected", "unrelated", "--jobs", "0").returncode, 2)

    def test_preview_affected_is_read_only_and_matches_run_selection(self):
        (self.root / "source").write_text("data")
        command = [sys.executable, "-c", "raise SystemExit('must not run')"]
        self.manifest.write_text(json.dumps({"tasks": {
            "setup": {"argv": command},
            "build": {"argv": command, "depends_on": ["setup"], "inputs": ["source"]},
            "report": {"argv": command, "depends_on": ["build"]},
            "other": {"argv": command},
        }}))
        result = self.cli("preview", self.manifest, "--affected", "source", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([task["name"] for task in json.loads(result.stdout)], ["setup", "build", "report"])
        limited = self.cli("preview", self.manifest, "build", "--affected", "source", "--json")
        self.assertEqual([task["name"] for task in json.loads(limited.stdout)], ["setup", "build"])
        empty = self.cli("preview", self.manifest, "--affected", "other-file", "--json")
        self.assertEqual(json.loads(empty.stdout), [])
        self.assertEqual(self.cli("preview", self.manifest, "--affected", "../outside").returncode, 2)
        self.assertFalse((self.root / ".runledger").exists())

    @unittest.skipUnless(shutil.which("git"), "Git no está instalado")
    def test_run_affected_from_git_and_reference(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                                  capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        (self.root / "source").write_text("first")
        self.manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
            "inputs": ["source"], "outputs": ["out"],
        }}}))
        git("add", "source", "workflow.json")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=" + str(self.root / "no-hooks"), "commit", "-qm", "initial")
        base = git("rev-parse", "HEAD")
        empty = self.cli("run", self.manifest, "--git", "--json")
        self.assertEqual(json.loads(empty.stdout)["status"], "no_tasks")
        (self.root / "source").write_text("second")
        preview = self.cli("preview", self.manifest, "--base", base, "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual([task["name"] for task in json.loads(preview.stdout)], ["build"])
        self.assertFalse((self.root / ".runledger").exists())
        result = self.cli("run", self.manifest, "--base", base, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["selection"]["base"], base)
        self.assertEqual(record["tasks"][0]["name"], "build")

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

    def test_validate_english_text_and_json(self):
        result = self.cli("validate", self.manifest, "--language", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Valid workflow", result.stdout)
        self.manifest.write_text('{"tasks": {"a": {"argv": ["a"], "depends_on": ["missing"]}}}')
        result = self.cli("validate", self.manifest, "--language", "en", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["diagnostics"][0]["message"], "Unknown task: missing")
        result = self.cli("validate", self.manifest, "--language", "en")
        self.assertIn("unknown_task: Unknown task: missing", result.stderr)

    def test_run_english_reports_invalid_workflow_before_creating_state(self):
        self.manifest.write_text('{"tasks": {"a": {"argv": ["a"], "depends_on": ["missing"]}}}')
        result = self.cli("run", self.manifest, "--language", "en")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown_task: Unknown task: missing", result.stderr)
        self.assertIn("/tasks/a/depends_on", result.stderr)
        self.assertFalse((self.root / ".runledger").exists())
        self.manifest.write_text('{"tasks": {}}')
        result = self.cli("run", self.manifest, "--language", "en")
        self.assertIn("The document must contain a nonempty 'tasks' object", result.stderr)
        self.assertIn("'$schema'", result.stderr)
        missing = self.cli("run", self.root / "missing.json", "--language", "en")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("read_error: Could not read", missing.stderr)

    def test_explain_shows_cache_reason(self):
        result = self.cli("run", self.manifest, "--explain")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Cache: Disabled for this task", result.stdout)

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
        self.assertIn("Unknown task: missing", result.stderr)

    def test_failed_task_exits_one(self):
        self.manifest.write_text(json.dumps({"tasks": {
            "fail": {"argv": [sys.executable, "-c", "raise SystemExit(4)"]},
        }}))
        result = self.cli("run", self.manifest, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
