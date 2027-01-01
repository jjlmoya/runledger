import tomllib
import unittest
from pathlib import Path

from tools.check_distribution import discovery_metadata


class DistributionMetadataTests(unittest.TestCase):
    def test_project_metadata_supports_discovery(self):
        project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]
        headers = [
            "Summary: " + project["description"],
            "Keywords: " + ",".join(project["keywords"]),
            *("Classifier: " + value for value in project["classifiers"]),
            *(f"Project-URL: {name}, {url}" for name, url in project["urls"].items()),
        ]
        metadata = "\n".join(headers).encode()
        self.assertIn("workflow", discovery_metadata(metadata)[1])
        for missing in ("Summary:", "Keywords:", "Classifier:", "Project-URL: Homepage,"):
            with self.subTest(missing=missing):
                incomplete = "\n".join(line for line in headers if not line.startswith(missing)).encode()
                with self.assertRaisesRegex(ValueError, "discovery metadata"):
                    discovery_metadata(incomplete)
