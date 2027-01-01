import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from runledger.ci_scaffold import ACTION_REF, DESTINATION, initialize_github_actions
from runledger.model import WorkflowError


class CiScaffoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "project").mkdir()
        self.workflow = self.root / "project/workflow.json"
        self.workflow.write_text(json.dumps({"tasks": {
            "collect": {"argv": ["{python}", "-c", "print('collect')"], "pass_env": ["API_TOKEN"]},
            "report": {"argv": ["{python}", "-c", "print('report')"], "depends_on": ["collect"]},
            "other": {"argv": ["{python}", "-c", "print('other')"], "pass_env": ["OTHER_TOKEN"]},
        }}), encoding="utf-8")

    def cli(self, *args):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        return subprocess.run([sys.executable, "-m", "runledger", "ci", "init", *args], cwd=self.root,
                              env=env, capture_output=True, text=True, encoding="utf-8")

    def test_creates_pinned_workflow_for_selected_targets(self):
        result = self.cli("project/workflow.json", "--target", "report", "--jobs", "2", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads(result.stdout)
        self.assertEqual(info["required_env"], ["API_TOKEN"])
        self.assertEqual(info["workflow"], "project/workflow.json")
        content = (self.root / DESTINATION).read_text(encoding="utf-8")
        self.assertIn(f"uses: {ACTION_REF}", content)
        self.assertIn('workflow: "project/workflow.json"', content)
        self.assertIn('targets: "report"', content)
        self.assertIn("jobs: '2'", content)
        self.assertNotIn("API_TOKEN", content)
        self.assertNotIn("OTHER_TOKEN", content)

    def test_default_runs_all_and_preserves_existing_file(self):
        info = initialize_github_actions(self.workflow, root=self.root)
        self.assertEqual(info["required_env"], ["API_TOKEN", "OTHER_TOKEN"])
        destination = self.root / DESTINATION
        original = destination.read_bytes()
        self.assertNotIn("targets:", original.decode())
        self.assertNotIn("upload-artifact", original.decode())
        with self.assertRaisesRegex(WorkflowError, "Ya existe"):
            initialize_github_actions(self.workflow, root=self.root)
        self.assertEqual(destination.read_bytes(), original)

    def test_evidence_generates_upload_for_success_and_failure(self):
        result = self.cli("project/workflow.json", "--target", "report", "--evidence", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["evidence"])
        content = (self.root / DESTINATION).read_text(encoding="utf-8")
        self.assertIn("bundle-path: ${{ runner.temp }}/runledger-evidence.zip", content)
        self.assertIn("junit-path: ${{ runner.temp }}/runledger-junit.xml", content)
        self.assertIn("always() && (steps.ledger.outputs.bundle-path != '' || steps.ledger.outputs.junit-path != '')", content)
        self.assertIn("uses: actions/upload-artifact@v4", content)
        self.assertIn("retention-days: 7", content)
        self.assertNotIn("bundle-include-artifacts", content)
        self.assertNotIn("show-logs", content)

    def test_action_ref_override_requires_a_full_commit_sha(self):
        ref = "example-org/workflow-action@" + "a" * 40
        result = self.cli("project/workflow.json", "--action-ref", ref, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["action"], ref)
        self.assertIn(f"uses: {ref}", (self.root / DESTINATION).read_text(encoding="utf-8"))

    def test_rejects_unsafe_action_refs_before_writing(self):
        for ref in ("example/action@main", "example/action@v1", "example/action@abc", "example/..@" + "a" * 40,
                    "example/action@" + "a" * 40 + "\n  run: injected", "${{ secrets.TOKEN }}", "../action@" + "a" * 40):
            with self.subTest(ref=ref):
                result = self.cli("project/workflow.json", "--action-ref", ref)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.root / ".github").exists())

    def test_requirements_are_installed_before_the_action_with_a_quoted_path(self):
        requirements = self.root / "project/requirements with spaces.txt"
        requirements.write_text("packaging==25.0\n", encoding="utf-8")
        result = self.cli("project/workflow.json", "--requirements", "project/requirements with spaces.txt", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["requirements"], "project/requirements with spaces.txt")
        content = (self.root / DESTINATION).read_text(encoding="utf-8")
        self.assertIn('RUNLEDGER_REQUIREMENTS: "project/requirements with spaces.txt"', content)
        self.assertIn('python -m pip install --requirement="$RUNLEDGER_REQUIREMENTS"', content)
        self.assertLess(content.index("Install Python dependencies"), content.index(ACTION_REF))

    def test_python_version_is_used_for_setup_and_action(self):
        result = self.cli("project/workflow.json", "--python-version", "3.13", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["python_version"], "3.13")
        content = (self.root / DESTINATION).read_text(encoding="utf-8")
        self.assertEqual(content.count("python-version: '3.13'"), 2)

    def test_rejects_invalid_python_versions_without_writing(self):
        for version in ("3.10", "2.7", "3", "3.13\nother: value", "${{ secrets.VERSION }}", "latest"):
            with self.subTest(version=version):
                result = self.cli("project/workflow.json", "--python-version", version)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.root / ".github").exists())

    def test_release_example_matches_generated_workflow_and_smoke_test(self):
        repository = Path(__file__).resolve().parents[1]
        example = Path("examples/release-check")
        (self.root / example).mkdir(parents=True)
        for name in ("workflow.json", "requirements.txt"):
            shutil.copyfile(repository / example / name, self.root / example / name)
        initialize_github_actions(example / "workflow.json", root=self.root, targets=["report"], jobs=2,
                                  requirements=example / "requirements.txt", python_version="3.13")
        generated = (self.root / DESTINATION).read_text(encoding="utf-8")
        committed = (repository / DESTINATION).read_text(encoding="utf-8")
        self.assertEqual(generated, committed)
        smoke = (repository / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn(f"uses: {ACTION_REF}", smoke)

    def test_rejects_missing_external_and_expression_requirements(self):
        unsafe = self.root / "${{ secrets.TOKEN }}.txt"
        unsafe.write_text("", encoding="utf-8")
        for path in ("missing.txt", "../outside.txt", unsafe.name, "project"):
            with self.subTest(path=path):
                result = self.cli("project/workflow.json", "--requirements", path)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.root / ".github").exists())

    def test_rejects_invalid_options_without_creating_files(self):
        for args in (("--target", "missing"), ("--jobs", "0"), ("--jobs", "-1")):
            with self.subTest(args=args):
                result = self.cli("project/workflow.json", *args)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.root / ".github").exists())
        with self.assertRaisesRegex(WorkflowError, "dentro"):
            initialize_github_actions("../outside.json", root=self.root)
        unsafe = self.root / "${{ secrets.TOKEN }}.json"
        unsafe.write_bytes(self.workflow.read_bytes())
        with self.assertRaisesRegex(WorkflowError, "Ruta"):
            initialize_github_actions(unsafe, root=self.root)

    def test_rejects_symlinked_destination(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        try:
            (self.root / ".github").symlink_to(elsewhere, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        with self.assertRaisesRegex(WorkflowError, "enlaces"):
            initialize_github_actions(self.workflow, root=self.root)
        self.assertFalse(list(elsewhere.iterdir()))


if __name__ == "__main__":
    unittest.main()
