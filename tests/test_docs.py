import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

from runledger.cli import _parser
from runledger.model import load_workflow


ROOT = Path(__file__).resolve().parents[1]


class DocumentationTests(unittest.TestCase):
    def test_readme_csv_example_runs(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        block = re.search(r"```sh\n(runledger csv inspect measurements\.csv\n.*?)\n```", readme, re.S)
        self.assertIsNotNone(block)
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "measurements.csv").write_text(
                "service,latency_ms\napi,12\nworker,8\n", encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            for line in block.group(1).splitlines():
                args = shlex.split(line)
                self.assertEqual(args[0], "runledger")
                result = subprocess.run([sys.executable, "-m", "runledger", *args[1:]], cwd=directory,
                                        env=env, check=True, capture_output=True, text=True, encoding="utf-8")
                self.assertTrue(result.stdout.strip())
            self.assertTrue((Path(directory) / "build" / "report.md").is_file())

    def test_installed_style_quickstart_commands(self):
        guide = (ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
        block = re.search(r"```sh\n(runledger init .*?)\n```", guide, re.S)
        self.assertIsNotNone(block)
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "PYTHONPATH": str(ROOT)}
            outputs = []
            for line in block.group(1).splitlines():
                args = shlex.split(line)
                self.assertEqual(args[0], "runledger")
                result = subprocess.run([sys.executable, "-m", "runledger", *args[1:]], cwd=directory,
                                        env=env, check=True, capture_output=True, text=True, encoding="utf-8")
                outputs.append(result.stdout)
            self.assertIn("Cache: No cached result", outputs[1])
            self.assertIn("Cache: Reused verified result", outputs[2])
            self.assertTrue((Path(directory) / "my-project/build/report.md").is_file())
            self.assertTrue(outputs[3].strip())

    def test_development_workflow_tracks_both_test_suites(self):
        workflow = load_workflow(ROOT / "runledger.dev.json")
        self.assertEqual(set(workflow.plan()), {"python-tests", "dashboard-tests"})
        self.assertEqual(workflow.tasks["python-tests"].argv[1:4], ("-m", "tools.profile_tests", "--top"))
        self.assertEqual(workflow.tasks["dashboard-tests"].argv[0], "node")
        self.assertTrue((ROOT / workflow.tasks["dashboard-tests"].argv[1]).is_file())
        self.assertFalse(any(task.cache for task in workflow.tasks.values()))

    def test_readme_starter_evidence_commands_work_from_checkout(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        block = re.search(r"~~~sh\n(python3 -m runledger events ID[^\n]*\n.*?)\n~~~", readme, re.S)
        self.assertIsNotNone(block)
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "PYTHONPATH": str(ROOT)}

            def invoke(args):
                return subprocess.run([sys.executable, "-m", "runledger", *args], cwd=directory,
                                      env=env, check=True, capture_output=True, text=True, encoding="utf-8").stdout

            invoke(["init", "my-project"])
            run = json.loads(invoke(["run", "my-project/workflow.json", "report", "--json"]))
            for line in block.group(1).splitlines():
                args = shlex.split(line)
                self.assertEqual(args[:3], ["python3", "-m", "runledger"])
                output = invoke([run["id"] if arg == "ID" else arg for arg in args[3:]])
                self.assertTrue(output.strip())
            self.assertTrue((Path(directory) / "run.zip").is_file())

    def test_readme_starter_cache_example_matches_output(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        example = re.search(r"On the second run,.*?~~~text\n(.*?)\n~~~", readme, re.S)
        self.assertIsNotNone(example)
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "my-project"

            def run_cli(*args):
                return subprocess.run(
                    [sys.executable, "-m", "runledger", *map(str, args)],
                    cwd=ROOT, check=True, capture_output=True, text=True,
                ).stdout

            run_cli("init", project, "--language", "en")
            args = ("run", project / "workflow.json", "report", "--explain", "--language", "en")
            first = run_cli(*args)
            second = run_cli(*args)
            self.assertIn("Cache: No cached result", first)
            self.assertEqual("\n".join(second.splitlines()[1:]), example.group(1))

    def test_readme_quickstart_commands_match_cli(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        commands = []
        for line in readme.splitlines():
            words = shlex.split(line) if line.startswith(("python3 -m runledger ", "py -3 -m runledger ")) else []
            if words:
                commands.append(words[words.index("runledger") + 1:])
        self.assertIn(["dashboard"], commands)
        self.assertIn(["init", "my-project", "--language", "en"], commands)
        for args in commands:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                self.assertIsNotNone(_parser().parse_args(args).command)

    def test_english_guide_commands_match_cli(self):
        guide = (ROOT / "docs" / "usage.en.md").read_text(encoding="utf-8")
        commands = 0
        for line in guide.splitlines():
            if not line.startswith("python -m runledger "):
                continue
            args = shlex.split(line)[3:]
            if ">" in args:
                args = args[:args.index(">")]
            with self.subTest(command=line):
                try:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        _parser().parse_args(args)
                except SystemExit as exc:
                    self.assertEqual(exc.code, 0)
            commands += 1
        self.assertGreaterEqual(commands, 30)

    def test_readme_and_english_guide_local_links_exist(self):
        for document in (ROOT / "README.md", ROOT / "docs" / "usage.en.md"):
            text = document.read_text(encoding="utf-8")
            links = re.findall(r'\]\(([^)]+)\)|(?:href|src)="([^"]+)"', text)
            for pair in links:
                link = pair[0] or pair[1]
                parsed = urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                with self.subTest(document=document.name, link=link):
                    self.assertTrue((document.parent / unquote(parsed.path)).exists())

    def test_readme_section_links_and_screenshots(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        links = re.findall(r'\]\(([^)]+)\)|href="([^"]+)"', readme)
        for markdown, html in links:
            link = markdown or html
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc or not parsed.fragment:
                continue
            document = ROOT / unquote(parsed.path) if parsed.path else ROOT / "README.md"
            with self.subTest(link=link):
                headings = re.findall(r"^#{1,6} (.+)$", document.read_text(encoding="utf-8"), re.MULTILINE)
                anchors = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}
                self.assertIn(unquote(parsed.fragment), anchors)
        screenshots = re.findall(r"!\[([^\]]*)\]\((docs/screenshots/[^)]+\.jpg)\)", readme)
        self.assertTrue(screenshots)
        for alt, name in screenshots:
            with self.subTest(screenshot=name):
                self.assertTrue(alt.strip())
                data = (ROOT / name).read_bytes()
                self.assertTrue(data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"))


if __name__ == "__main__":
    unittest.main()
