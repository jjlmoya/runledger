from html.parser import HTMLParser
from html import unescape
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

from runledger import __version__
from runledger.engine import run_workflow
from runledger.model import load_workflow
from tools.build_website import STARTERS, build, build_starter
from tools.check_starters import DownloadLinks, EXTRA_GUIDES, GUIDES, verify_archive


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("href", "src") and value:
                self.paths.append(value)


class WebsiteTests(unittest.TestCase):
    def test_build_contains_real_reports_and_resolvable_local_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary) / "site"
            build(site)
            page = (site / "index.html").read_text(encoding="utf-8")
            illustration = Path(__file__).resolve().parents[1] / "docs/visuals/cache-journey.svg"
            self.assertEqual((site / "assets/cache-journey.svg").read_bytes(), illustration.read_bytes())
            social = Path(__file__).resolve().parents[1] / "docs/visuals/social-preview.png"
            self.assertEqual((site / "assets/social-preview.png").read_bytes(), social.read_bytes())
            self.assertIn('property="og:image" content="https://jjlmoya.github.io/runledger/assets/social-preview.png"', page)
            self.assertIn('src="assets/cache-journey.svg"', page)
            homepage = "https://jjlmoya.github.io/runledger/"
            self.assertIn(f'<link rel="canonical" href="{homepage}">', page)
            metadata = re.search(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', page, re.DOTALL)
            self.assertIsNotNone(metadata)
            software = json.loads(metadata.group(1))
            self.assertEqual(software["@context"], "https://schema.org")
            self.assertEqual(software["softwareVersion"], __version__)
            self.assertEqual(software["codeRepository"], "https://github.com/jjlmoya/runledger")
            self.assertEqual(software["installUrl"], homepage + "get-started.html")
            self.assertEqual(software["downloadUrl"], f"https://github.com/jjlmoya/runledger/releases/download/v{__version__}/runledger-{__version__}-py3-none-any.whl")
            self.assertNotIn("{{VERSION}}", page)
            sitemap = ElementTree.parse(site / "sitemap.xml")
            self.assertEqual(sitemap.find("{*}url/{*}loc").text, homepage)
            self.assertIn(homepage + "replay.html", [node.text for node in sitemap.findall("{*}url/{*}loc")])
            self.assertIn(homepage + "get-started.html", [node.text for node in sitemap.findall("{*}url/{*}loc")])
            guide = (site / "get-started.html").read_text(encoding="utf-8")
            self.assertNotIn("{{VERSION}}", guide)
            self.assertIn("The PyPI package named", guide)
            self.assertIn("https://github.com/jjlmoya/runledger/releases/latest", guide)
            self.assertIn(f"/v{__version__}/runledger-{__version__}-py3-none-any.whl", guide)
            self.assertIn(".venv/bin/python -m runledger", guide)
            self.assertIn(r".\.venv\Scripts\python.exe -m runledger", guide)
            guide_links = Links()
            guide_links.feed(guide)
            for link in guide_links.paths:
                parsed = urlsplit(link)
                if not parsed.scheme and parsed.path:
                    with self.subTest(first_run_link=link):
                        self.assertTrue((site / parsed.path).exists())
            self.assertIn(homepage + "sitemap.xml", (site / "robots.txt").read_text(encoding="utf-8"))
            links = Links()
            links.feed(page)
            for link in links.paths:
                parsed = urlsplit(link)
                if not parsed.scheme and parsed.path:
                    with self.subTest(link=link):
                        self.assertTrue((site / parsed.path).exists())
            for name in ("fresh", "cached", "failed"):
                report = (site / "reports" / f"{name}.html").read_text(encoding="utf-8")
                self.assertIn("Runledger execution report", report)
            self.assertIn("cached", (site / "reports/cached.html").read_text(encoding="utf-8"))
            self.assertIn("Failure diagnosis", (site / "reports/failed.html").read_text(encoding="utf-8"))
            self.assertIn("reconcile", (site / "reports/inventory.html").read_text(encoding="utf-8"))
            self.assertIn("summarize", (site / "reports/csv-exports.html").read_text(encoding="utf-8"))
            self.assertIn("cached", (site / "reports/csv-exports-cached.html").read_text(encoding="utf-8"))
            self.assertTrue((site / "assets/catalog-csv-exports.jpg").is_file())
            self.assertIn("use-cases/python-csv-directory-reports.html", page)
            scripts_report = (site / "reports/existing-scripts.html").read_text(encoding="utf-8")
            self.assertIn("publish", scripts_report)
            self.assertIn("cached", scripts_report)
            module_report = (site / "reports/module-report.html").read_text(encoding="utf-8")
            self.assertIn("publish", module_report)
            self.assertIn("cached", module_report)
            sitemap_urls = [node.text for node in sitemap.findall("{*}url/{*}loc")]
            for guide in (site / "use-cases").glob("*.html"):
                content = guide.read_text(encoding="utf-8")
                self.assertIn(f'<link rel="canonical" href="{homepage}use-cases/{guide.name}">', content)
                self.assertIn(f"{homepage}use-cases/{guide.name}", sitemap_urls)
                self.assertIn('name="description"', content)
                guide_links = Links()
                guide_links.feed(content)
                for link in guide_links.paths:
                    parsed = urlsplit(link)
                    if not parsed.scheme and parsed.path:
                        with self.subTest(guide=guide.name, link=link):
                            self.assertTrue((guide.parent / parsed.path).exists())
            self.assertEqual({guide.name for guide in (site / "use-cases").glob("*.html")},
                             set(GUIDES.values()) | set(EXTRA_GUIDES))
            self.assertIn("use-cases/python-csv-report-automation.html", page)
            self.assertTrue((site / "assets/catalog-basic.jpg").is_file())
            self.assertTrue((site / "assets/catalog-existing-scripts.jpg").is_file())
            csv_guide = (site / "use-cases/python-csv-report-automation.html").read_text(encoding="utf-8")
            code_blocks = re.findall(r"<pre><code>(.*?)</code></pre>", csv_guide, re.DOTALL)
            example = json.loads((Path(__file__).resolve().parents[1] / "examples/basic/workflow.json").read_text(encoding="utf-8"))
            workflow_block = next(block for block in code_blocks if block.lstrip().startswith("{"))
            self.assertEqual(json.loads(unescape(workflow_block))["report"], example["tasks"]["report"])
            recordings = json.loads((site / "recordings.json").read_text(encoding="utf-8"))
            self.assertEqual([item["name"] for item in recordings], ["fresh", "cached", "failed"])
            self.assertTrue(all((site / item["report"]).is_file() for item in recordings))
            self.assertIn({"task": "publish", "status": "skipped"}, recordings[2]["steps"])
            self.assertTrue(any(step.get("status") == "cached" for step in recordings[1]["steps"]))
            self.assertTrue(all(set(step) <= {"task", "status"} for item in recordings for step in item["steps"]))
            impact = json.loads((site / "impact-demo.json").read_text(encoding="utf-8"))
            self.assertEqual([case["key"] for case in impact], ["unchanged", "sales", "publisher", "invalid"])
            self.assertEqual([[task["status"] for task in case["tasks"]] for case in impact],
                             [["cached", "cached"], ["succeeded", "succeeded"],
                              ["cached", "succeeded"], ["failed", "skipped"]])
            self.assertIn("| Pen | 5 |", impact[1]["report"])
            self.assertIn("Reviewed for publication.", impact[2]["report"])
            self.assertIsNone(impact[3]["report"])
            self.assertNotIn(str(site), json.dumps(impact))
            self.assertIn(homepage + "impact-demo.html", sitemap_urls)
            self.assertTrue((site / "impact-demo.mjs").is_file())
            self.assertIn('href="impact-demo.html"', page)
            self.assertIn(homepage + "workflow-builder.html", sitemap_urls)
            self.assertIn('href="workflow-builder.html"', page)
            for name in ("workflow-builder.html", "workflow-builder.mjs", "workflow-builder-ui.mjs", "workflow-import.mjs"):
                self.assertTrue((site / name).is_file())
            builder = Links()
            builder.feed((site / "workflow-builder.html").read_text(encoding="utf-8"))
            for link in builder.paths:
                parsed = urlsplit(link)
                if not parsed.scheme and parsed.path:
                    self.assertTrue((site / parsed.path).exists(), link)
            benchmark = json.loads((site / "partitioned-benchmark.json").read_text(encoding="utf-8"))
            self.assertTrue(benchmark["reports_match"])
            self.assertEqual(benchmark["changed_tasks"], {"east": "succeeded", "west": "cached", "report": "succeeded"})
            self.assertNotIn("{{", (site / "use-cases/partitioned-python-sales.html").read_text(encoding="utf-8"))
            replay = Links()
            replay.feed((site / "replay.html").read_text(encoding="utf-8"))
            for link in replay.paths:
                parsed = urlsplit(link)
                if not parsed.scheme and parsed.path:
                    with self.subTest(replay_link=link):
                        self.assertTrue((site / parsed.path).exists())

    def test_ci_evidence_guide_generates_a_working_workflow(self):
        repository = Path(__file__).resolve().parents[1]
        guide = (repository / "website/use-cases/github-actions-workflow-evidence.html").read_text(encoding="utf-8")
        blocks = re.findall(r"<pre(?:\s[^>]*)?><code>(.*?)</code></pre>", guide, re.DOTALL)
        self.assertEqual(len(blocks), 2)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "basic.zip"
            build_starter("basic", archive)
            project = root / "project"
            with ZipFile(archive) as source:
                source.extractall(project)
            env = {**os.environ, "PYTHONPATH": str(repository)}
            for line in unescape(blocks[0]).splitlines():
                command = shlex.split(line)
                self.assertEqual(command[0], "runledger")
                result = subprocess.run([sys.executable, "-m", "runledger", *command[1:]], cwd=project,
                                        env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
            workflow = (project / ".github/workflows/runledger.yml").read_text(encoding="utf-8")
            self.assertIn("bundle-path:", workflow)
            self.assertIn("junit-path:", workflow)
            self.assertIn("actions/upload-artifact@v4", workflow)
            self.assertTrue((project / "build/report.md").is_file())

    def test_downloadable_starters_run_and_reuse_results(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, files in STARTERS.items():
                with self.subTest(starter=name):
                    archive = root / f"{name}.zip"
                    repeat = root / f"{name}-repeat.zip"
                    build_starter(name, archive)
                    build_starter(name, repeat)
                    self.assertEqual(archive.read_bytes(), repeat.read_bytes())
                    verify_archive(name, archive.read_bytes())
                    extracted = root / name
                    with ZipFile(archive) as source:
                        self.assertEqual(set(source.namelist()), {*files, "README.txt"})
                        source.extractall(extracted)
                    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
                    if name == "csv-exports":
                        def cli(*args):
                            return subprocess.run([sys.executable, "-m", "runledger", *args], cwd=extracted,
                                                  env=env, capture_output=True, text=True, timeout=30)

                        initialized = cli("init", ".", "--csv-directory", "exports", "--group-by", "service",
                                          "--sum-column", "requests")
                        self.assertEqual(initialized.returncode, 0, initialized.stderr)
                        for status in ("succeeded", "cached"):
                            result = cli("run", "workflow.json", "report", "--json")
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual([task["status"] for task in json.loads(result.stdout)["tasks"]], [status, status])
                        (extracted / "new-export.csv").rename(extracted / "exports/day-03.csv")
                        result = cli("run", "workflow.json", "report", "--json")
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual([task["status"] for task in json.loads(result.stdout)["tasks"]],
                                         ["succeeded", "succeeded"])
                        self.assertIn("| api | 3 | 295 |", (extracted / "build/report.md").read_text(encoding="utf-8"))
                        continue
                    if name == "partitioned-sales":
                        for args in (("generate.py", "--rows", "10"), ("-m", "runledger", "run", "workflow.json", "report"),
                                     ("add_sale.py", "east")):
                            result = subprocess.run([sys.executable, *args], cwd=extracted, env=env,
                                                    capture_output=True, text=True, timeout=30)
                            self.assertEqual(result.returncode, 0, result.stderr)
                        result = subprocess.run([sys.executable, "-m", "runledger", "run", "workflow.json", "report", "--json"],
                                                cwd=extracted, env=env, capture_output=True, text=True, timeout=30)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual({task["name"]: task["status"] for task in json.loads(result.stdout)["tasks"]},
                                         {"east": "succeeded", "west": "cached", "report": "succeeded"})
                        continue
                    if name in ("existing-scripts", "module-report"):
                        def cli(*args):
                            return subprocess.run([sys.executable, "-m", "runledger", *args], cwd=extracted,
                                                  env=env, capture_output=True, text=True, encoding="utf-8",
                                                  errors="replace", timeout=30)

                        report = ("--script", "scripts/report.py") if name == "existing-scripts" else ("--module", "sales_pipeline.report")
                        publish = ("--script", "scripts/publish.py") if name == "existing-scripts" else ("--module", "sales_pipeline.publish")
                        for args in (("init", ".", *report, "--input", "data/sales.csv",
                                      "--output", "build/report.md", "--language", "en"),
                                     ("task", "add", "workflow.json", "publish", *publish,
                                      "--input", "build/report.md", "--output", "build/published.md", "--depends-on", "run", "--language", "en")):
                            result = cli(*args)
                            self.assertEqual(result.returncode, 0, result.stderr)
                        workflow = load_workflow(extracted / "workflow.json")
                        self.assertEqual(workflow.tasks["publish"].depends_on, ("run",))
                        for status in ("succeeded", "cached"):
                            result = cli("run", "workflow.json", "publish", "--json")
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual([task["status"] for task in json.loads(result.stdout)["tasks"]], [status, status])
                        with (extracted / "data/sales.csv").open("a", encoding="utf-8") as stream:
                            stream.write("Pen,5\n")
                        result = cli("run", "workflow.json", "publish", "--json")
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual([task["status"] for task in json.loads(result.stdout)["tasks"]], ["succeeded", "succeeded"])
                        self.assertIn("Pen", (extracted / "build/published.md").read_text(encoding="utf-8"))
                        if name == "module-report":
                            formatting = extracted / "src/sales_pipeline/formatting.py"
                            source = formatting.read_text(encoding="utf-8")
                            formatting.write_text(source.replace("return value", 'return "Item " + value', 1), encoding="utf-8")
                            result = cli("run", "workflow.json", "publish", "--json")
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual([task["status"] for task in json.loads(result.stdout)["tasks"]], ["succeeded", "succeeded"])
                            self.assertIn("Item Pen", (extracted / "build/published.md").read_text(encoding="utf-8"))
                        continue
                    workflow = load_workflow(extracted / "workflow.json")
                    if name == "failure-recovery":
                        def cli(*args):
                            return subprocess.run([sys.executable, "-m", "runledger", *args], cwd=extracted,
                                                  env=env, capture_output=True, text=True, timeout=30)

                        failed = cli("run", "workflow.json", "--keep-going", "--json")
                        self.assertEqual(failed.returncode, 1, failed.stderr)
                        record = json.loads(failed.stdout)
                        self.assertEqual([task["status"] for task in record["tasks"]], ["succeeded", "failed", "skipped"])
                        diagnosis = cli("diagnose", record["id"], "--markdown", "--language", "en")
                        self.assertEqual(diagnosis.returncode, 0, diagnosis.stderr)
                        self.assertIn("validate", diagnosis.stdout)
                        (extracted / "rules.json").write_text('{"maximum_units": 20}\n', encoding="utf-8")
                        resumed = cli("run", "workflow.json", "--resume", record["id"], "--json")
                        self.assertEqual(resumed.returncode, 0, resumed.stderr)
                        self.assertEqual([task["status"] for task in json.loads(resumed.stdout)["tasks"]],
                                         ["resumed", "succeeded", "succeeded"])
                        self.assertTrue((extracted / "build/report.md").is_file())
                        continue
                    command = [sys.executable, "-m", "runledger", "run", "workflow.json", "report", "--explain", "--language", "en"]
                    for expected in ("succeeded", "cached"):
                        result = subprocess.run(command, cwd=extracted, env=env, capture_output=True, text=True, timeout=30)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(expected, result.stdout)
                    self.assertTrue((extracted / "build/report.md").is_file())
                    csv = extracted / ("measurements.csv" if name == "basic" else "receipts/day-01.csv")
                    with csv.open("a", encoding="utf-8") as stream:
                        stream.write("\n")
                    third = run_workflow(workflow, ["report"])
                    self.assertEqual([task["status"] for task in third["tasks"]], ["succeeded", "succeeded"])

    def test_published_starter_verification_rejects_modified_archives(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "basic.zip"
            build_starter("basic", path)
            with ZipFile(path) as original:
                entries = {name: original.read(name) for name in original.namelist()}
            entries["process.py"] = b"x" + entries["process.py"][1:]
            modified = BytesIO()
            with ZipFile(modified, "w") as archive:
                for name, content in entries.items():
                    archive.writestr(name, content)
            with self.assertRaisesRegex(ValueError, "content differs"):
                verify_archive("basic", modified.getvalue())
            entries["../extra"] = b"unexpected"
            modified = BytesIO()
            with ZipFile(modified, "w") as archive:
                for name, content in entries.items():
                    archive.writestr(name, content)
            with self.assertRaisesRegex(ValueError, "file list differs"):
                verify_archive("basic", modified.getvalue())

    def test_starter_contents_are_independent_of_checkout_line_endings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original.zip"
            build_starter("basic", original)
            with ZipFile(original) as archive:
                for name in STARTERS["basic"]:
                    path = root / "examples/basic" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(name).replace(b"\n", b"\r\n"))
            with patch("tools.build_website.ROOT", root):
                converted = root / "converted.zip"
                build_starter("basic", converted)
            self.assertEqual(original.read_bytes(), converted.read_bytes())

    def test_every_starter_has_a_download_link_in_its_guide(self):
        self.assertEqual(set(GUIDES), set(STARTERS))
        root = Path(__file__).resolve().parents[1]
        for name, guide in GUIDES.items():
            parser = DownloadLinks()
            parser.feed((root / "website/use-cases" / guide).read_text(encoding="utf-8"))
            self.assertIn(f"../starters/{name}.zip", parser.links)

    def test_refuses_to_overwrite_existing_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "keep.txt"
            path.write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "new or empty"):
                build(path.parent)
            self.assertEqual(path.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
