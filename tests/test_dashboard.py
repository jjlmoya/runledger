import http.client
import json
import subprocess
import sys
from threading import Thread
import unittest

from runledger.dashboard import DashboardServer, demo_workflow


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


if __name__ == "__main__":
    unittest.main()
