import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.start_codespace import forwarded_origin

ROOT = Path(__file__).resolve().parents[1]


class CodespaceTests(unittest.TestCase):
    def test_forwarded_origin_requires_both_variables(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(forwarded_origin(8765))
        with patch.dict(os.environ, {"CODESPACE_NAME": "example"}, clear=True):
            with self.assertRaises(ValueError):
                forwarded_origin(8765)
        with patch.dict(os.environ, {"CODESPACE_NAME": "example", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"}, clear=True):
            self.assertEqual(forwarded_origin(8765), "https://example-8765.app.github.dev")

    def test_devcontainer_port_matches_startup_default(self):
        config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text(encoding="utf-8"))
        self.assertEqual(config["forwardPorts"], [8765])
        self.assertEqual(config["portsAttributes"]["8765"]["onAutoForward"], "openBrowser")
        self.assertIn("start_codespace.py", config["postStartCommand"])

    @unittest.skipIf(os.name == "nt", "The dev container runs on Linux")
    def test_forwarded_example_can_run_and_reuse_cache(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryFile() as log:
            root = Path(temporary)
            shutil.copytree(ROOT / "runledger", root / "runledger", ignore=shutil.ignore_patterns("__pycache__"))
            (root / "tools").mkdir()
            shutil.copy(ROOT / "tools/start_codespace.py", root / "tools")
            (root / "examples").mkdir()
            (root / "examples/basic").mkdir()
            for name in ("workflow.json", "process.py", "measurements.csv"):
                shutil.copy(ROOT / "examples/basic" / name, root / "examples/basic")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = {**os.environ, "CODESPACE_NAME": "example", "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"}
            env.pop("PYTHONPATH", None)
            origin = f"https://example-{port}.app.github.dev"
            headers = {"Host": origin.removeprefix("https://"), "Origin": origin}
            process = subprocess.Popen([sys.executable, "tools/start_codespace.py", "--port", str(port), "--foreground"],
                                       cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)

            def request(method, path, body=None, request_headers=None):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    connection.request(method, path, body=body, headers=request_headers or headers)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            try:
                deadline = time.monotonic() + 20
                while True:
                    try:
                        status, state = request("GET", "/api/state")
                        break
                    except (OSError, http.client.HTTPException):
                        if process.poll() is not None or time.monotonic() >= deadline:
                            log.seek(0)
                            self.fail(f"Dashboard did not start: {log.read().decode(errors='replace')}")
                        time.sleep(0.1)
                self.assertEqual(status, 200)
                self.assertTrue(state["can_run"])
                self.assertEqual(len(state["runs"]), 1)
                status, result = request("POST", "/api/run", '{"fresh":false}',
                                         {**headers, "Content-Type": "application/json", "X-Runledger-Token": state["token"]})
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertEqual([task["status"] for task in result["tasks"]], ["cached", "cached"])
                self.assertEqual(request("GET", "/api/state", request_headers={**headers, "Origin": "https://evil.example"})[0], 403)
            finally:
                process.terminate()
                process.wait(timeout=10)
