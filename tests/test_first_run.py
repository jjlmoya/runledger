import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import BadZipFile

from tools.build_website import build_starter
from tools.check_first_run import (GuideBlocks, ROOT, check_ci_evidence, check_csv_directory, check_csv_exports_starter, check_csv_globs, check_csv_scaffold, check_existing_scripts, check_inventory_template, check_partitioned_starter, check_script_starter,
                                   guide_blocks, published_guide, validate_home_metadata, verify_published_wheel)


class FirstRunGuideTests(unittest.TestCase):
    def test_csv_glob_guide_ignores_drafts_and_rebuilds(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check_csv_globs(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)})
            self.assertIn("| api | 3 | 295 |", (root / "glob-csv/build/report.md").read_text(encoding="utf-8"))

    def test_csv_exports_starter_checks_published_commands_before_running(self):
        source = (ROOT / "website/use-cases/python-csv-directory-reports.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check_csv_exports_starter(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)}, published=False)
            self.assertIn("| api | 3 | 295 |", (root / "exports-starter/build/report.md").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=source.replace("--sum-column requests", "--sum-column other").encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differs"):
                check_csv_exports_starter(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_csv_directory_guide_rebuilds_after_new_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check_csv_directory(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)})
            self.assertIn("| api | 4 | 365 |", (root / "directory-csv/build/report.md").read_text(encoding="utf-8"))

    def test_csv_scaffold_guide_runs_and_rejects_changed_public_commands(self):
        source = (ROOT / "website/use-cases/python-csv-report-automation.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            check_csv_scaffold(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)}, published=False)
            self.assertIn("| new-service | 1 | 10 |", (root / "own-csv/build/report.md").read_text(encoding="utf-8"))
        altered = source.replace("--group-by service", "--group-by other")
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=altered.encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differs"):
                check_csv_scaffold(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_inventory_template_guide_runs_and_rejects_changed_public_commands(self):
        source = (ROOT / "website/use-cases/python-inventory-csv.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            check_inventory_template(Path(sys.executable), root, env, published=False)
            self.assertIn("| North | NOTEBOOK | 14 |", (root / "inventory-demo/build/report.md").read_text())
        altered = source.replace("--template inventory", "--template sales")
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=altered.encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differs"):
                check_inventory_template(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_published_wheel_checksum_is_required_before_install(self):
        url = "https://github.com/jjlmoya/runledger/releases/download/v0.8.19/runledger-0.8.19-py3-none-any.whl"
        name = url.rsplit("/", 1)[1]
        wheel = b"wheel bytes"
        digest = hashlib.sha256(wheel).hexdigest()
        sums = f"{digest}  {name}\n".encode()
        with patch("tools.check_first_run.release_asset", side_effect=[sums, wheel]) as fetch:
            self.assertEqual(verify_published_wheel(url), digest)
            self.assertEqual(fetch.call_args_list[0].args[0], url.rsplit("/", 1)[0] + "/SHA256SUMS")
        for invalid in (b"", sums + sums, b"not a checksum\n", f"{digest}  other.whl\n".encode()):
            with self.subTest(invalid=invalid), patch("tools.check_first_run.release_asset", return_value=invalid) as fetch:
                with self.assertRaises(ValueError):
                    verify_published_wheel(url)
                self.assertEqual(fetch.call_count, 1)
        with patch("tools.check_first_run.release_asset", side_effect=[sums, b"modified"]):
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify_published_wheel(url)
        with patch("tools.check_first_run.release_asset") as fetch:
            with self.assertRaisesRegex(ValueError, "URL"):
                verify_published_wheel("https://example.com/runledger.whl")
            fetch.assert_not_called()

    def test_guide_has_install_and_run_commands_for_both_platforms(self):
        blocks = guide_blocks()
        for platform in ("posix", "windows"):
            self.assertIn("sys.version_info", blocks[f"{platform}-install"])
            self.assertIn("runledger run", blocks[f"{platform}-run"])
            self.assertEqual(blocks[f"{platform}-run"].count("runledger run"), 2)

    def test_duplicate_blocks_are_rejected(self):
        parser = GuideBlocks()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parser.feed('<pre data-guide="posix-install">one</pre><pre data-guide="posix-install">two</pre>')

    def test_published_guide_must_match_trusted_commands(self):
        source = (ROOT / "website/get-started.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.7")
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=source.encode())):
            blocks, url, version = published_guide()
        self.assertEqual(version, "0.8.7")
        self.assertIn(url, blocks["posix-install"])
        tampered = source.replace(".venv/bin/python -m runledger init", "echo unexpected; .venv/bin/python -m runledger init")
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=tampered.encode())):
            with self.assertRaisesRegex(ValueError, "differ"):
                published_guide()

    def test_published_guide_rejects_mismatched_release_urls(self):
        source = (ROOT / "website/get-started.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.7")
        source = source.replace("runledger-0.8.7-py3", "runledger-0.8.6-py3", 1)
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=source.encode())):
            with self.assertRaises(ValueError):
                published_guide()

    def test_published_guide_requires_project_install_notice(self):
        source = (ROOT / "website/get-started.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.13")
        source = source.replace("The PyPI package named", "The package named")
        with patch("tools.check_first_run.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=source.encode())):
            with self.assertRaisesRegex(ValueError, "PyPI"):
                published_guide()

    def test_home_metadata_rejects_wrong_repository_or_version(self):
        source = (ROOT / "website/index.html").read_text(encoding="utf-8").replace("{{VERSION}}", "0.8.13")
        self.assertEqual(validate_home_metadata(source, "0.8.13")["name"], "Runledger")
        with self.assertRaisesRegex(ValueError, "metadata"):
            validate_home_metadata(source, "0.8.14")
        with self.assertRaisesRegex(ValueError, "metadata"):
            validate_home_metadata(source.replace("jjlmoya/runledger", "another/runledger"), "0.8.13")
        with self.assertRaisesRegex(ValueError, "metadata"):
            validate_home_metadata("<html></html>", "0.8.13")

    def test_existing_scripts_rejects_changed_public_commands_before_execution(self):
        source = (ROOT / "website/use-cases/run-existing-python-scripts.html").read_text(encoding="utf-8")
        altered = source.replace("runledger init . --script", "runledger init other --script")
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=altered.encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differ"):
                check_existing_scripts(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_existing_scripts_rejects_changed_public_archive_before_execution(self):
        source = (ROOT / "website/use-cases/run-existing-python-scripts.html").read_bytes()
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", side_effect=[source, b"invalid archive"]), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaises(BadZipFile):
                check_existing_scripts(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_existing_scripts_follows_verified_public_guide_and_archive(self):
        source = (ROOT / "website/use-cases/run-existing-python-scripts.html").read_text(encoding="utf-8")
        source = source.replace("\n", "\r\n").encode("utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "starter.zip"
            build_starter("existing-scripts", archive)
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            with patch("tools.check_starters.fetch", side_effect=[source, archive.read_bytes()]):
                check_existing_scripts(Path(sys.executable), root, env, published=True)
            self.assertIn("NewProduct", (root / "existing-scripts/build/published.md").read_text(encoding="utf-8"))

    def test_module_guide_runs_verified_public_starter(self):
        source = (ROOT / "website/use-cases/run-python-package-modules.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "starter.zip"
            build_starter("module-report", archive)
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            with patch("tools.check_starters.fetch", side_effect=[source.encode(), archive.read_bytes()]):
                check_script_starter(Path(sys.executable), root, env, name="module-report", published=True)
            self.assertIn("NewProduct", (root / "module-report/build/published.md").read_text(encoding="utf-8"))

    def test_ci_evidence_guide_rejects_changed_public_commands(self):
        source = (ROOT / "website/use-cases/github-actions-workflow-evidence.html").read_text(encoding="utf-8")
        altered = source.replace("--target report --evidence", "--target report --evidence --unexpected")
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=altered.encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differ"):
                check_ci_evidence(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_ci_evidence_guide_runs_verified_public_starter(self):
        source = (ROOT / "website/use-cases/github-actions-workflow-evidence.html").read_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "starter.zip"
            build_starter("basic", archive)
            with patch("tools.check_starters.fetch", side_effect=[source, archive.read_bytes()]):
                check_ci_evidence(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)}, published=True)
            workflow = (root / "ci-evidence/.github/workflows/runledger.yml").read_text(encoding="utf-8")
            self.assertIn("actions/upload-artifact@v4", workflow)

    def test_partitioned_guide_rejects_changed_public_commands(self):
        source = (ROOT / "website/use-cases/partitioned-python-sales.html").read_text(encoding="utf-8")
        altered = source.replace("python add_sale.py east", "python add_sale.py west")
        with tempfile.TemporaryDirectory() as temporary, \
                patch("tools.check_starters.fetch", return_value=altered.encode()), \
                patch("tools.check_first_run.subprocess.run") as execute:
            with self.assertRaisesRegex(ValueError, "differs"):
                check_partitioned_starter(Path(sys.executable), Path(temporary), {}, published=True)
            execute.assert_not_called()

    def test_partitioned_guide_runs_verified_public_starter(self):
        source = (ROOT / "website/use-cases/partitioned-python-sales.html").read_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "starter.zip"
            build_starter("partitioned-sales", archive)
            with patch("tools.check_starters.fetch", side_effect=[source, archive.read_bytes()]):
                check_partitioned_starter(Path(sys.executable), root, {**os.environ, "PYTHONPATH": str(ROOT)}, published=True)
            self.assertIn("Pen", (root / "partitioned-sales/build/report.md").read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "POSIX shell guard")
    def test_old_python_does_not_create_a_virtual_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            python = root / "python3"
            python.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$CALLS"\n'
                              'case "$1" in --version) exit 0;; -c) exit 1;; *) exit 99;; esac\n',
                              encoding="utf-8")
            python.chmod(0o755)
            calls = root / "calls"
            env = {**os.environ, "PATH": str(root), "CALLS": str(calls)}
            result = subprocess.run(["/bin/sh", "-c", guide_blocks()["posix-install"]], cwd=root,
                                    env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls.read_text().splitlines(), ["--version", "-c"])
            self.assertFalse((root / ".venv").exists())


if __name__ == "__main__":
    unittest.main()
