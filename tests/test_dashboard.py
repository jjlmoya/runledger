import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

from runledger.dashboard import DashboardServer, demo_workflow, public_run
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = demo_workflow()
        cls.workflow = cls.demo.__enter__()
        cls.server = DashboardServer(("127.0.0.1", 0), cls.workflow)
        cls.thread = Thread(target=cls.server.serve_forever)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()
        cls.demo.__exit__(None, None, None)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def state(self):
        status, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_assets_and_redacted_state(self):
        for path, expected in (("/", b"Panel de ejecuciones"), ("/dashboard.css", b".workspace-grid"),
                               ("/dashboard.js", b"renderGraph")):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(expected, body)
        state = self.state()
        self.assertGreaterEqual(len(state["runs"]), 3)
        self.assertTrue(state["token"])
        self.assertNotIn("argv", json.dumps(state))
        self.assertNotIn(str(self.workflow.root), json.dumps(state))
        self.assertEqual(state["runs"][0]["tasks"][-1]["dependencies"], ["aggregate", "check_quality"])

    def test_run_reuses_cache_or_forces_execution(self):
        token = self.state()["token"]
        headers = {"Content-Type": "application/json", "X-Runledger-Token": token}
        for fresh, expected in ((False, "cached"), (True, "succeeded")):
            status, body = self.request("POST", "/api/run", json.dumps({"fresh": fresh}), headers)
            self.assertEqual(status, 200, body)
            run = json.loads(body)
            self.assertEqual(run["status"], "succeeded")
            self.assertEqual([task["status"] for task in run["tasks"]], [expected] * 4)
            self.assertEqual(self.state()["runs"][0]["id"], run["id"])

    def test_rejects_foreign_origins_and_hosts(self):
        for headers in ({"Origin": "https://example.com"}, {"Host": "example.com"}):
            self.assertEqual(self.request("GET", "/api/state", headers=headers)[0], 403)

    def test_rejects_invalid_requests(self):
        token = self.state()["token"]
        self.assertEqual(self.request("POST", "/api/run", "{}")[0], 403)
        headers = {"Content-Type": "application/json", "X-Runledger-Token": token}
        for body in ("{}", '{"fresh": 1}', '{"fresh": true, "command": "ignored"}', "invalid"):
            self.assertEqual(self.request("POST", "/api/run", body, headers)[0], 400)
        self.assertEqual(self.request("GET", "/../workflow.json")[0], 404)

    def test_cli_rejects_invalid_port(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "dashboard", "--port", "-1"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("puerto", result.stderr)


class ProjectDashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.server = DashboardServer(("127.0.0.1", 0), root=self.root)
        self.thread = Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_empty_project_is_read_only_without_creating_state(self):
        status, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertFalse(state["can_run"])
        self.assertIsNone(state["token"])
        self.assertEqual(state["runs"], [])
        self.assertFalse((self.root / ".runledger").exists())
        self.assertEqual(self.request("POST", "/api/run", '{"fresh":false}')[0], 403)

    def test_refresh_reads_runs_created_after_server_start(self):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "open('out', 'w').write('ok')"],
                      "outputs": ["out"], "env": {"SECRET": "private-value"}}
        }}), encoding="utf-8")
        result = run_workflow(load_workflow(manifest))
        status, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["runs"][0]["id"], result["id"])
        self.assertEqual(state["runs"][0]["tasks"][0]["outputs"], ["out"])
        self.assertNotIn("private-value", json.dumps(state))
        self.assertNotIn("argv", json.dumps(state))

    def test_legacy_task_without_provenance(self):
        record = {"tasks": [{"name": "old", "status": "succeeded", "outputs": {},
                             "provenance": "invalid", "cache": "invalid"}]}
        task = public_run(record)["tasks"][0]
        self.assertIsNone(task["dependencies"])
        self.assertIsNone(task["cache_reason"])

    def test_invalid_root_is_rejected(self):
        with self.assertRaises(WorkflowError):
            DashboardServer(("127.0.0.1", 0), root=self.root / "missing")
        with self.assertRaises(WorkflowError):
            DashboardServer(("127.0.0.1", 0))


if __name__ == "__main__":
    unittest.main()
