import http.client
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from threading import Thread
from types import SimpleNamespace
from urllib.parse import urlencode
import unittest
from unittest.mock import Mock, patch

from runledger.dashboard import DashboardHandler, DashboardServer, dashboard_origin, demo_workflow, public_run
from runledger.engine import run_workflow
from runledger.model import WorkflowError, load_workflow
from runledger.compare import compare_runs
from runledger.report import render_comparison
from runledger.storage import storage_path, write_json


# Keep shutdown of each temporary HTTP server prompt during the test suite.
SERVER_POLL_INTERVAL = 0.01


class DashboardStartupTests(unittest.TestCase):
    def test_forwarded_origin_is_explicit_and_validated(self):
        origin = "https://example-8765.app.github.dev"
        self.assertEqual(dashboard_origin(origin), origin)
        for invalid in ("http://example.com", "https://*.example.com", "https://example.com/",
                        "https://user@example.com", "https://example.com?x=1", "https://example.com:65536",
                        "https://example..com", "https://localhost"):
            with self.subTest(origin=invalid), self.assertRaises(WorkflowError):
                dashboard_origin(invalid)

    def test_forwarded_requests_require_the_configured_origin(self):
        origin = "https://example-8765.app.github.dev"
        host = "example-8765.app.github.dev"
        with tempfile.TemporaryDirectory() as temporary:
            with DashboardServer(("127.0.0.1", 0), root=Path(temporary), allowed_origin=origin) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
                thread.start()
                try:
                    for headers, expected in (({"Host": host, "Origin": origin}, 200),
                                              ({"Host": host}, 200),
                                              ({"Host": host, "Origin": "https://evil.example"}, 403),
                                              ({"Host": "evil.example", "Origin": origin}, 403)):
                        with self.subTest(headers=headers):
                            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                            try:
                                connection.request("GET", "/api/state", headers=headers)
                                response = connection.getresponse()
                                self.assertEqual(response.status, expected)
                                response.read()
                            finally:
                                connection.close()
                finally:
                    server.shutdown()
                    thread.join()

    def test_local_server_does_not_require_reverse_dns(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch("socket.getfqdn", side_effect=OSError("DNS unavailable")) as lookup:
                with DashboardServer(("127.0.0.1", 0), root=Path(temporary)) as server:
                    self.assertEqual(server.server_name, "127.0.0.1")
                    self.assertGreater(server.server_port, 0)
                lookup.assert_not_called()


class DashboardRequestTests(unittest.TestCase):
    def test_denied_posts_consume_bounded_bodies_before_responding(self):
        for route, allowed, can_run in (("/api/run", False, True), ("/api/run", True, False),
                                       ("/unknown", True, True)):
            with self.subTest(route=route, allowed=allowed, can_run=can_run):
                handler = DashboardHandler.__new__(DashboardHandler)
                handler.path = route
                handler.headers = Message()
                handler.headers["Content-Length"] = "4"
                handler.rfile = BytesIO(b"test")
                handler.connection = Mock()
                handler.server = SimpleNamespace(can_run=can_run)
                handler.send_json = Mock()

                def check_origin():
                    self.assertEqual(handler.rfile.tell(), 4)
                    return allowed

                handler.allowed = check_origin
                handler.do_POST()
                if allowed:
                    handler.send_json.assert_called_once()
                handler.connection.settimeout.assert_called_once_with(5)

    def test_oversized_denied_body_is_not_read(self):
        handler = DashboardHandler.__new__(DashboardHandler)
        handler.headers = Message()
        handler.headers["Content-Length"] = "16385"
        handler.rfile = BytesIO(b"unread")
        handler.connection = Mock()
        handler.allowed = lambda: False
        handler.do_POST()
        self.assertEqual(handler.rfile.tell(), 0)


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = demo_workflow()
        cls.workflow = cls.demo.__enter__()
        cls.server = DashboardServer(("127.0.0.1", 0), cls.workflow)
        cls.thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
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
        dashboard_js = self.request("GET", "/dashboard.js")[1]
        self.assertIn(b"showTaskLogs", dashboard_js)
        self.assertIn(b"Salida de tarea", dashboard_js)
        self.assertIn(b"compare-form", self.request("GET", "/")[1])
        self.assertIn(b"impact-form", self.request("GET", "/")[1])
        self.assertTrue(self.state()["can_analyze"])
        status, body = self.request("GET", "/api/impact?path=measurements.csv")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tasks"][0]["name"], "read_data")
        self.assertIn(b"renderComparison", dashboard_js)
        self.assertIn(b"requestVerification", dashboard_js)
        self.assertIn(b"verify-button", self.request("GET", "/")[1])
        self.assertIn(b"task-attempts", dashboard_js)
        state = self.state()
        self.assertGreaterEqual(len(state["runs"]), 3)
        self.assertTrue(state["token"])
        self.assertNotIn("argv", json.dumps(state))
        self.assertNotIn(str(self.workflow.root), json.dumps(state))
        self.assertEqual(state["runs"][0]["tasks"][-1]["dependencies"], ["aggregate", "check_quality"])
        critical = state["runs"][0]["critical_path"]
        self.assertEqual(critical["tasks"][0], "read_data")
        self.assertEqual(critical["tasks"][-1], "publish_report")
        self.assertGreaterEqual(critical["seconds"], 0)

    def test_attempt_metadata_is_redacted(self):
        record = {"id": "example", "tasks": [{"name": "build", "status": "succeeded", "attempts": [
            {"number": 1, "status": "failed", "returncode": 7, "elapsed_seconds": 0.1, "secret": "hidden"},
            {"number": 2, "status": "secret", "returncode": 0},
            {"number": 3, "status": "succeeded", "returncode": 0, "elapsed_seconds": float("inf")},
        ]}]}
        task = public_run(record)["tasks"][0]
        self.assertEqual([a["number"] for a in task["attempts"]], [1, 3])
        self.assertIsNone(task["attempts"][1]["elapsed_seconds"])
        self.assertNotIn("hidden", json.dumps(task))

    def test_diagnose_endpoint_is_read_only_and_validates_ids(self):
        run = self.state()["runs"][0]
        status, body = self.request("GET", "/api/diagnose?" + urlencode({"run": run["id"]}))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["run_id"], run["id"])
        self.assertEqual(result["issues"], [])
        self.assertNotIn(str(self.workflow.root), body.decode())
        self.assertNotIn("argv", body.decode())
        for path in ("/api/diagnose", "/api/diagnose?run=abcd", "/api/diagnose?run=" + "f" * 32,
                     "/api/diagnose?run=" + run["id"] + "&run=" + run["id"]):
            self.assertEqual(self.request("GET", path)[0], 400)

    def test_timeline_endpoint_is_read_only_and_validates_ids(self):
        run = self.state()["runs"][0]
        status, body = self.request("GET", "/api/timeline?" + urlencode({"run": run["id"]}))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["run_id"], run["id"])
        self.assertTrue(result["complete"])
        self.assertEqual({task["name"] for task in result["tasks"]}, {task["name"] for task in run["tasks"]})
        self.assertNotIn(str(self.workflow.root), body.decode())
        self.assertNotIn("argv", body.decode())
        for path in ("/api/timeline", "/api/timeline?run=abcd", "/api/timeline?run=" + "f" * 32,
                     "/api/timeline?run=" + run["id"] + "&run=" + run["id"]):
            self.assertEqual(self.request("GET", path)[0], 400)

    def test_estimate_endpoint_uses_selected_run_without_executing(self):
        runs = self.state()["runs"]
        status, body = self.request("GET", "/api/estimate?" + urlencode({"run": runs[0]["id"], "jobs": 2}))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["status"], "estimated")
        self.assertEqual(result["jobs"], 2)
        self.assertEqual({task["name"] for task in result["tasks"]}, {task["name"] for task in runs[0]["tasks"]})
        self.assertNotIn(str(self.workflow.root), body.decode())
        self.assertNotIn("argv", body.decode())
        cached = next(run for run in runs if any(task["status"] == "cached" for task in run["tasks"]))
        status, body = self.request("GET", "/api/estimate?" + urlencode({"run": cached["id"], "jobs": 1}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["reason"], "missing_fresh_tasks")
        for suffix in ("", "?run=abcd&jobs=2", "?run=" + runs[0]["id"] + "&jobs=0",
                       "?run=" + runs[0]["id"] + "&jobs=33", "?run=" + runs[0]["id"] + "&jobs=2&jobs=1"):
            self.assertEqual(self.request("GET", "/api/estimate" + suffix)[0], 400)
        self.assertEqual(len(self.state()["runs"]), len(runs))

    def test_scaling_endpoint_compares_workers_without_running_tasks(self):
        runs = self.state()["runs"]
        run = next(run for run in runs if run["status"] == "succeeded"
                   and all(task["status"] == "succeeded" for task in run["tasks"]))
        status, body = self.request("GET", "/api/estimate?" + urlencode({"run": run["id"], "scale_to": 4}))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["status"], "estimated")
        self.assertEqual([point["jobs"] for point in result["points"]], [1, 2, 3, 4])
        for point in result["points"]:
            status, body = self.request("GET", "/api/estimate?" + urlencode({"run": run["id"], "jobs": point["jobs"]}))
            self.assertEqual(status, 200)
            self.assertEqual(point["estimated_seconds"], json.loads(body)["estimated_seconds"])
        for suffix in ("&scale_to=0", "&scale_to=33", "&scale_to=2&jobs=2", "&scale_to=2&scale_to=3"):
            self.assertEqual(self.request("GET", "/api/estimate?run=" + run["id"] + suffix)[0], 400)
        self.assertEqual(len(self.state()["runs"]), len(runs))

    def test_html_report_endpoint_is_read_only_and_validates_parameters(self):
        run = self.state()["runs"][0]
        status, body = self.request("GET", "/api/report.html?" + urlencode({"run": run["id"], "language": "en"}))
        self.assertEqual(status, 200)
        self.assertIn(b"Runledger execution report", body)
        self.assertIn(run["id"].encode(), body)
        self.assertNotIn(b"argv", body)
        self.assertNotIn(str(self.workflow.root).encode(), body)
        self.assertIn(b'download="runledger-report.html"', self.request("GET", "/")[1])
        for path in ("/api/report.html", "/api/report.html?run=abc&language=en",
                     "/api/report.html?run=" + run["id"] + "&language=fr",
                     "/api/report.html?run=" + run["id"] + "&language=en&language=es"):
            self.assertEqual(self.request("GET", path)[0], 400)

    def test_stats_endpoint_returns_grouped_timings(self):
        status, body = self.request("GET", "/api/stats")
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertGreaterEqual(result["examined"], 3)
        self.assertTrue(result["groups"])
        self.assertIn("p95", result["groups"][0]["wall_seconds"])
        self.assertNotIn(str(self.workflow.root), body.decode())
        self.assertNotIn("argv", body.decode())
        self.assertEqual(self.request("GET", "/api/stats?limit=999")[0], 400)
        self.assertIn(b"stats-refresh", self.request("GET", "/")[1])

    def test_demo_task_logs_are_visible_in_the_dashboard(self):
        run = next(run for run in self.state()["runs"] if run["tasks"][0]["status"] == "succeeded")
        query = urlencode({"run": run["id"], "task": "read_data", "stream": "stdout"})
        status, body = self.request("GET", "/api/logs?" + query)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["streams"][0]["text"].splitlines(), ["Measurements read: 9."])

    def test_log_endpoint_selects_and_bounds_retry_attempts(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            manifest = root / "workflow.json"
            script = ("from pathlib import Path; import sys; p=Path('first'); first=not p.exists(); p.touch(); "
                      "sys.stdout.buffer.write(b'x'*70000 if first else b'second'); "
                      "sys.stderr.buffer.write(b'error' if first else b'ok'); sys.exit(7 if first else 0)")
            manifest.write_text(json.dumps({"tasks": {"build": {
                "argv": [sys.executable, "-c", script], "retries": 1,
            }}}))
            run = run_workflow(load_workflow(manifest))
            with DashboardServer(("127.0.0.1", 0), root=root) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
                thread.start()
                def request(query):
                    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
                    try:
                        connection.request("GET", "/api/logs?" + query)
                        response = connection.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        connection.close()
                try:
                    query = urlencode({"run": run["id"], "task": "build"})
                    status, first = request(query + "&attempt=1")
                    self.assertEqual(status, 200)
                    self.assertTrue(first["streams"][0]["truncated"])
                    self.assertEqual(len(first["streams"][0]["text"]), 64 * 1024)
                    self.assertEqual(first["streams"][1]["text"], "error")
                    status, second = request(query + "&attempt=2")
                    self.assertEqual(status, 200)
                    self.assertEqual([s["text"] for s in second["streams"]], ["second", "ok"])
                    self.assertFalse(second["streams"][0]["truncated"])
                    for suffix in ("&attempt=0", "&attempt=3", "&attempt=12", "&attempt=1&attempt=2"):
                        self.assertEqual(request(query + suffix)[0], 400)
                finally:
                    server.shutdown()
                    thread.join()

    def test_verify_checks_selected_run_without_exposing_errors(self):
        state = self.state()
        headers = {"Content-Type": "application/json", "X-Runledger-Token": state["token"]}
        status, body = self.request("POST", "/api/run", json.dumps({"fresh": True}), headers)
        self.assertEqual(status, 200, body)
        run = json.loads(body)
        route = "/api/verify?" + urlencode({"run": run["id"]})
        status, body = self.request("GET", route)
        self.assertEqual(status, 200, body)
        report = json.loads(body)
        self.assertEqual(report["status"], "verified")
        self.assertTrue(report["inputs"])
        source = self.workflow.root / "measurements.csv"
        original = source.read_bytes()
        try:
            source.write_bytes(original + b"\n")
            status, body = self.request("GET", route)
            self.assertEqual(status, 200)
            report = json.loads(body)
            self.assertEqual(report["status"], "changed")
            self.assertIn("changed", [item["status"] for item in report["inputs"]])
            self.assertNotIn(str(self.workflow.root), json.dumps(report))
        finally:
            source.write_bytes(original)
        for invalid in ("/api/verify", "/api/verify?run=abcd", "/api/verify?run=" + "z" * 32,
                        route + "&extra=1", route + "&run=" + run["id"]):
            with self.subTest(path=invalid):
                self.assertEqual(self.request("GET", invalid)[0], 400)

    def test_reproducibility_endpoint_uses_configured_workflow_without_running(self):
        run = self.state()["runs"][0]
        route = "/api/verify?" + urlencode({"run": run["id"], "workflow": "1"})
        status, body = self.request("GET", route)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["reproducibility"]["status"], "verified")
        self.assertNotIn(str(self.workflow.root), body.decode())
        self.assertNotIn("argv", body.decode())
        manifest = self.workflow.root / "workflow.json"
        original = manifest.read_bytes()
        try:
            config = json.loads(original)
            config["tasks"]["read_data"]["argv"] = ["never-execute"]
            manifest.write_text(json.dumps(config), encoding="utf-8")
            status, body = self.request("GET", route)
            self.assertEqual(status, 200)
            check = json.loads(body)["reproducibility"]
            self.assertEqual(check["status"], "changed")
            self.assertIn("argv", check["tasks"][0]["fields"])
            self.assertEqual(check["tasks"][-1]["reason"], "dependency_changed")
        finally:
            manifest.write_bytes(original)
        for suffix in ("&workflow=0", "&workflow=1&workflow=1", "&workflow=/tmp/file"):
            self.assertEqual(self.request("GET", "/api/verify?run=" + run["id"] + suffix)[0], 400)

    def test_logs_endpoint_returns_bounded_streams_without_local_paths(self):
        run = next(run for run in self.state()["runs"] if run["tasks"][0]["status"] == "succeeded")
        log_path = self.workflow.root / ".runledger" / "runs" / run["id"] / "read_data.stdout"
        log_path.write_bytes(b"head\n" + b"x" * (70 * 1024) + b"tail")
        query = urlencode({"run": run["id"], "task": "read_data"})
        status, body = self.request("GET", "/api/logs?" + query)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["status"], "succeeded")
        stdout = next(stream for stream in result["streams"] if stream["name"] == "stdout")
        self.assertTrue(stdout["truncated"])
        self.assertEqual(len(stdout["text"].encode("utf-8")), 64 * 1024)
        self.assertTrue(stdout["text"].endswith("tail"))
        self.assertNotIn("head", stdout["text"])
        self.assertNotIn(str(self.workflow.root), json.dumps(result))

        log_path.write_bytes(b"raw: \xff")
        status, body = self.request("GET", "/api/logs?" + query)
        self.assertEqual(status, 200)
        result = json.loads(body)
        stdout = next(stream for stream in result["streams"] if stream["name"] == "stdout")
        self.assertEqual(stdout["text"], "raw: \ufffd")

    def test_logs_endpoint_explains_cached_tasks_and_rejects_invalid_queries(self):
        state = self.state()
        headers = {"Content-Type": "application/json", "X-Runledger-Token": state["token"]}
        status, body = self.request("POST", "/api/run", json.dumps({"fresh": False}), headers)
        self.assertEqual(status, 200, body)
        cached = json.loads(body)
        self.assertEqual({task["status"] for task in cached["tasks"]}, {"cached"})
        query = urlencode({"run": cached["id"], "task": "read_data"})
        status, body = self.request("GET", "/api/logs?" + query)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["streams"], [])
        self.assertEqual(result["status"], "cached")
        for path in ("/api/logs", "/api/logs?run=bad&task=../secret",
                     "/api/logs?run=bad&task=valid&extra=value",
                     "/api/logs?run=bad&task=one&task=two"):
            self.assertEqual(self.request("GET", path)[0], 400)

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

    def test_cli_requires_a_workflow_to_enable_project_execution(self):
        result = subprocess.run([sys.executable, "-m", "runledger", "dashboard", "--allow-run", "--no-browser"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--workflow", result.stderr)


class ProjectDashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.server = DashboardServer(("127.0.0.1", 0), root=self.root)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def test_task_budget_endpoint_is_read_only_and_validates_queries(self):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"build": {"argv": [sys.executable, "-c", "pass"],
                                                           "env": {"TOKEN": "secret-value"}}}}))
        workflow = load_workflow(manifest)
        first, second = run_workflow(workflow), run_workflow(workflow)
        first["tasks"][0]["elapsed_seconds"] = 1
        second["tasks"][0]["elapsed_seconds"] = 3
        for record in (first, second):
            write_json(self.root / ".runledger" / "runs" / record["id"] / "record.json", record)
        query = urlencode({"before": first["id"], "after": second["id"], "limit": "0.5"})
        status, result = self.request("GET", "/api/task-budget?" + query)
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "regressed")
        self.assertEqual(result["tasks"], [{"name": "build", "delta_seconds": 2, "regressed": True}])
        self.assertNotIn("secret-value", json.dumps(result))
        for invalid in (query + "&limit=1", query.replace("0.5", "nan"), query.replace(first["id"], "../bad"), ""):
            self.assertEqual(self.request("GET", "/api/task-budget?" + invalid)[0], 400)
        second["jobs"] = 2
        write_json(self.root / ".runledger" / "runs" / second["id"] / "record.json", second)
        self.assertEqual(self.request("GET", "/api/task-budget?" + query)[1]["reason"], "different_execution_conditions")

    def test_public_run_exposes_only_known_interruption_reasons(self):
        record = {"id": "a" * 32, "status": "interrupted", "tasks": [], "interruption": "run_timeout"}
        self.assertEqual(public_run(record)["interruption"], "run_timeout")
        record["interruption"] = "secret-value"
        self.assertIsNone(public_run(record)["interruption"])
        record["status"] = "succeeded"
        record["interruption"] = "run_timeout"
        self.assertIsNone(public_run(record)["interruption"])

    def test_public_run_filters_fingerprint_check_paths(self):
        record = {"id": "a" * 32, "status": "interrupted", "tasks": [], "interruption": "fingerprint_unverified",
                  "fingerprint_checks": [{"name": "build", "status": "changed", "paths": ["data.csv", "../secret", "bad\npath"]},
                                         {"name": "bad/name", "status": "changed", "paths": ["secret"]}]}
        self.assertEqual(public_run(record)["fingerprint_checks"],
                         [{"name": "build", "status": "changed", "paths": ["data.csv"]}])

    def request(self, method, path, body=None, headers=None, *, timeout=10):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=timeout)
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
        self.assertFalse(state["can_analyze"])
        self.assertEqual(self.request("GET", "/api/impact?path=data.csv")[0], 400)
        self.assertEqual(state["runs"], [])
        self.assertFalse((self.root / ".runledger").exists())

    def test_running_a_configured_project_requires_opt_in_and_reloads_the_workflow(self):
        manifest = self.root / "workflow.json"
        def write_workflow(value):
            manifest.write_text(json.dumps({"tasks": {"build": {
                "argv": [sys.executable, "-c", f"from pathlib import Path; Path('result').write_text({value!r})"],
                "outputs": ["result"],
            }}}), encoding="utf-8")
        write_workflow("first")
        with self.assertRaises(WorkflowError):
            DashboardServer(("127.0.0.1", 0), root=self.root, allow_run=True)
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            try:
                state = self.request("GET", "/api/state")[1]
                self.assertTrue(state["can_run"])
                self.assertFalse(state["is_demo"])
                self.assertTrue(state["can_analyze"])
                headers = {"Content-Type": "application/json", "X-Runledger-Token": state["token"]}
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}')[0], 403)
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true,"argv":[]}', headers)[0], 400)
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}', {**headers, "Origin": "https://example.com"})[0], 403)
                status, result = self.request("POST", "/api/run", '{"fresh":true}', headers)
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertEqual((self.root / "result").read_text(), "first")
                write_workflow("second")
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}', headers)[0], 200)
                self.assertEqual((self.root / "result").read_text(), "second")
                manifest.write_text("{", encoding="utf-8")
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}', headers)[0], 400)
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_dashboard_run_can_be_observed_and_cancelled_by_its_request_key(self):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {"slow": {"argv": [sys.executable, "-c",
            "from pathlib import Path; import time; Path('started').touch(); time.sleep(90)"]}}}), encoding="utf-8")
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            serving = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            serving.start()
            headers = {"Content-Type": "application/json", "X-Runledger-Token": server.token,
                       "X-Runledger-Run-Key": "a" * 32}
            result = []
            worker = Thread(target=lambda: result.append(self.request("POST", "/api/run", '{"fresh":true}', headers, timeout=60)))
            worker.start()
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if not worker.is_alive():
                        self.fail(f"La solicitud terminó antes de iniciar la tarea: {result!r}")
                    state = self.request("GET", "/api/state")[1]
                    # The run record is written before the child is launched.
                    # Wait for the child too, since process creation can hold
                    # up other server threads on a busy Windows runner.
                    if (self.root / "started").is_file() and any(run["status"] == "running" for run in state["runs"]):
                        break
                    time.sleep(0.05)
                else:
                    self.fail(f"No se observó la ejecución activa. Estado: {state['runs']!r}; respuesta: {result!r}")
                self.assertEqual(self.request("GET", "/api/stats")[0], 200)
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}', headers)[0], 409)
                self.assertEqual(self.request("POST", "/api/cancel-run", "{}", {**headers, "X-Runledger-Run-Key": "b" * 32})[0], 409)
                self.assertEqual(self.request("POST", "/api/cancel-run", "{}")[0], 403)
                self.assertEqual(self.request("POST", "/api/cancel-run", '{"extra":1}', headers)[0], 400)
                self.assertEqual(self.request("POST", "/api/cancel-run", "{}", headers)[0], 200)
                worker.join(8)
                self.assertFalse(worker.is_alive())
                self.assertEqual(result[0][1]["status"], "interrupted")
                self.assertEqual(result[0][1]["interruption"], "cancel_requested")
                self.assertEqual(self.request("POST", "/api/cancel-run", "{}", headers)[0], 409)
            finally:
                server.request_cancel(shutdown=True)
                worker.join(10)
                server.shutdown()
                serving.join()
                self.server = original

    def test_dashboard_runs_only_selected_targets_and_dependencies(self):
        manifest = self.root / "workflow.json"
        tasks = {name: {"argv": [sys.executable, "-c", f"from pathlib import Path; Path('{name}').touch()"]}
                 for name in ("build", "publish", "other")}
        tasks["publish"]["depends_on"] = ["build"]
        manifest.write_text(json.dumps({"tasks": tasks}))
        self.assertEqual(self.request("GET", "/api/targets")[0], 403)
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            headers = {"Content-Type": "application/json", "X-Runledger-Token": server.token}
            try:
                self.assertEqual(self.request("GET", "/api/targets")[1]["targets"], list(tasks))
                self.assertEqual(self.request("GET", "/api/targets?extra=1")[0], 400)
                for targets in ([], ["../bad"], ["publish", "publish"], [1], ["unknown"]):
                    status, _ = self.request("POST", "/api/run", json.dumps({"fresh": True, "targets": targets}), headers)
                    self.assertEqual(status, 400)
                self.assertFalse((self.root / "build").exists())
                status, result = self.request("POST", "/api/run", '{"fresh":true,"targets":["publish"]}', headers)
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertEqual([task["name"] for task in result["tasks"]], ["build", "publish"])
                self.assertTrue((self.root / "build").exists())
                self.assertTrue((self.root / "publish").exists())
                self.assertFalse((self.root / "other").exists())
                tasks.pop("publish")
                manifest.write_text(json.dumps({"tasks": tasks}))
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true,"targets":["publish"]}', headers)[0], 400)
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_dashboard_plan_is_read_only_and_reflects_cache_and_targets(self):
        manifest = self.root / "workflow.json"
        tasks = {name: {"argv": [sys.executable, "-c", f"from pathlib import Path; Path('{name}').touch()"],
                        "outputs": [name], "cache": True, "env": {"TOKEN": "secret-value"}}
                 for name in ("build", "publish", "other")}
        tasks["publish"]["depends_on"] = ["build"]
        manifest.write_text(json.dumps({"tasks": tasks}))
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            try:
                self.assertEqual(self.request("GET", "/api/targets")[1]["targets"], list(tasks))
                status, result = self.request("GET", "/api/plan?target=publish")
                self.assertEqual(status, 200)
                self.assertEqual([task["name"] for task in result["tasks"]], ["build", "publish"])
                self.assertEqual([task["status"] for task in result["tasks"]], ["execute", "deferred"])
                self.assertEqual(result["tasks"][1]["dependencies"], ["build"])
                self.assertNotIn("secret-value", json.dumps(result))
                self.assertFalse((self.root / ".runledger").exists())
                self.assertFalse((self.root / "build").exists())
                baseline = run_workflow(load_workflow(manifest), ["publish"])
                cached = self.request("GET", "/api/plan?target=publish")[1]["tasks"]
                self.assertEqual([task["status"] for task in cached], ["cached", "cached"])
                fresh = self.request("GET", "/api/plan?target=publish&fresh=1")[1]["tasks"]
                self.assertEqual([task["status"] for task in fresh], ["execute", "deferred"])
                query = "/api/plan?target=publish&against=" + baseline["id"]
                status, explained = self.request("GET", query)
                self.assertEqual(status, 200)
                self.assertEqual([task["comparison"] for task in explained["explanation"]["tasks"]], ["same", "same"])
                self.assertNotIn("secret-value", json.dumps(explained))
                status, fresh_explanation = self.request("GET", query + "&fresh=1")
                self.assertEqual(status, 200)
                self.assertEqual([task["status"] for task in fresh_explanation["tasks"]], ["execute", "deferred"])
                self.assertEqual([task["comparison"] for task in fresh_explanation["explanation"]["tasks"]],
                                 ["same", "unavailable"])
                tasks["build"]["env"]["TOKEN"] = "changed-secret"
                manifest.write_text(json.dumps({"tasks": tasks}))
                status, changed = self.request("GET", query)
                self.assertEqual(status, 200)
                self.assertIn("environment", changed["explanation"]["tasks"][0]["fields"])
                self.assertNotIn("changed-secret", json.dumps(changed))
                for query in ("target=unknown", "target=../bad", "target=build&target=publish", "fresh=2", "extra=1"):
                    self.assertEqual(self.request("GET", "/api/plan?" + query)[0], 400)
                for query in ("against=bad", "against=" + "a" * 32, "against=" + baseline["id"] + "&against=" + baseline["id"]):
                    self.assertEqual(self.request("GET", "/api/plan?" + query)[0], 400)
                self.assertEqual(self.request("POST", "/api/run", '{"fresh":true}')[0], 403)
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_dashboard_resume_verifies_outputs_and_keeps_original_scope(self):
        manifest = self.root / "workflow.json"
        tasks = {
            "build": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('build.txt').write_text('good')"],
                      "outputs": ["build.txt"]},
            "publish": {"argv": [sys.executable, "-c", "from pathlib import Path; import sys; sys.exit(0 if Path('ready').exists() else 1)"],
                        "depends_on": ["build"]},
            "other": {"argv": [sys.executable, "-c", "from pathlib import Path; Path('other').touch()"]},
        }
        manifest.write_text(json.dumps({"tasks": tasks}))
        source = run_workflow(load_workflow(manifest), ["publish"])
        self.assertEqual(source["status"], "failed")
        (self.root / "ready").touch()
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            headers = {"Content-Type": "application/json", "X-Runledger-Token": server.token}
            body = {"fresh": False, "resume": source["id"]}
            try:
                status, preview = self.request("GET", "/api/plan?resume=" + source["id"])
                self.assertEqual(status, 200)
                self.assertEqual([task["status"] for task in preview["tasks"]], ["resumed", "execute"])
                for invalid in ({**body, "fresh": True}, {**body, "targets": ["other"]}, {**body, "resume": "bad"}):
                    self.assertEqual(self.request("POST", "/api/run", json.dumps(invalid), headers)[0], 400)
                for query in ("resume=bad", "resume=" + source["id"] + "&fresh=1", "resume=" + source["id"] + "&target=other"):
                    self.assertEqual(self.request("GET", "/api/plan?" + query)[0], 400)
                status, result = self.request("POST", "/api/run", json.dumps(body), headers)
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertEqual([task["status"] for task in result["tasks"]], ["resumed", "succeeded"])
                self.assertFalse((self.root / "other").exists())
                self.assertEqual(self.request("POST", "/api/run", json.dumps({**body, "resume": result["id"]}), headers)[0], 400)
                (self.root / "build.txt").write_text("changed")
                status, result = self.request("POST", "/api/run", json.dumps(body), headers)
                self.assertEqual(status, 200)
                self.assertNotEqual(result["tasks"][0]["status"], "resumed")
                self.assertEqual((self.root / "build.txt").read_text(), "good")
                other = self.root / "different.json"
                other.write_text(json.dumps({"tasks": {"fail": {"argv": [sys.executable, "-c", "raise SystemExit(1)"]}}}))
                foreign = run_workflow(load_workflow(other))
                self.assertEqual(self.request("POST", "/api/run", json.dumps({**body, "resume": foreign["id"]}), headers)[0], 400)
                (self.root / "ready").unlink()
                all_source = run_workflow(load_workflow(manifest))
                self.assertEqual(all_source["status"], "failed")
                tasks["new"] = {"argv": [sys.executable, "-c", "from pathlib import Path; Path('new').touch()"]}
                manifest.write_text(json.dumps({"tasks": tasks}))
                (self.root / "ready").touch()
                status, result = self.request("POST", "/api/run", json.dumps({**body, "resume": all_source["id"]}), headers)
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertTrue((self.root / "other").exists())
                self.assertFalse((self.root / "new").exists())
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_dashboard_worker_limit_and_resource_schedule(self):
        manifest = self.root / "workflow.json"
        tasks = {name: {"argv": [sys.executable, "-c", "pass"], "resources": resources}
                 for name, resources in (("a", ["db"]), ("b", ["db"]), ("c", []), ("final", []))}
        tasks["final"]["depends_on"] = ["a", "b", "c"]
        manifest.write_text(json.dumps({"tasks": tasks}))
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            headers = {"Content-Type": "application/json", "X-Runledger-Token": server.token}
            try:
                self.assertEqual(self.request("GET", "/api/state")[1]["default_jobs"], 1)
                status, result = self.request("GET", "/api/plan?jobs=3&target=final")
                self.assertEqual(status, 200)
                self.assertEqual(result["schedule"]["jobs"], 3)
                self.assertEqual([wave["tasks"] for wave in result["schedule"]["waves"]], [["a", "c"], ["b"], ["final"]])
                self.assertEqual(result["schedule"]["waves"][0]["resources"], ["db"])
                self.assertFalse((self.root / ".runledger").exists())
                for jobs in ("0", "17", "1.5", "2&jobs=3", ""):
                    self.assertEqual(self.request("GET", "/api/plan?jobs=" + jobs)[0], 400)
                for jobs in (0, 17, True, 1.5, "2"):
                    self.assertEqual(self.request("POST", "/api/run", json.dumps({"fresh": True, "jobs": jobs}), headers)[0], 400)
                status, result = self.request("POST", "/api/run", '{"fresh":true,"jobs":3,"targets":["final"]}', headers)
                self.assertEqual((status, result["status"], result["jobs"]), (200, "succeeded", 3))
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_dashboard_runs_only_previewed_affected_tasks_and_records_selection(self):
        manifest = self.root / "workflow.json"
        tasks = {name: {"argv": [sys.executable, "-c", f"from pathlib import Path; Path('{name}').touch()"]}
                 for name in ("build", "publish", "other")}
        tasks["build"]["inputs"] = ["input.txt"]
        tasks["publish"]["depends_on"] = ["build"]
        manifest.write_text(json.dumps({"tasks": tasks}))
        (self.root / "input.txt").write_text("data")
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest, allow_run=True) as server:
            original = self.server
            self.server = server
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            headers = {"Content-Type": "application/json", "X-Runledger-Token": server.token}
            try:
                preview = self.request("GET", "/api/impact?path=input.txt")[1]
                body = {"fresh": True, "impact": {"paths": ["input.txt"]}, "impact_sha256": preview["selection_sha256"]}
                plan_query = urlencode({"path": "input.txt", "impact_sha256": preview["selection_sha256"], "fresh": "1", "jobs": "3"})
                status, plan = self.request("GET", "/api/plan?" + plan_query)
                self.assertEqual(status, 200)
                self.assertEqual([task["name"] for task in plan["tasks"]], ["build", "publish"])
                self.assertEqual(plan["schedule"]["jobs"], 3)
                self.assertFalse((self.root / ".runledger").exists())
                for invalid in (plan_query + "&target=other", plan_query + "&git=1", "path=input.txt", "impact_sha256=bad"):
                    self.assertEqual(self.request("GET", "/api/plan?" + invalid)[0], 400)
                for invalid in ({**body, "targets": ["other"]}, {**body, "impact": {"git": False}},
                                {**body, "impact_sha256": "bad"}, {**body, "impact": {"paths": []}}):
                    self.assertEqual(self.request("POST", "/api/run", json.dumps(invalid), headers)[0], 400)
                tasks["publish"]["depends_on"] = ["build", "other"]
                manifest.write_text(json.dumps({"tasks": tasks}))
                self.assertEqual(self.request("POST", "/api/run", json.dumps(body), headers)[0], 400)
                self.assertEqual(self.request("GET", "/api/plan?" + plan_query)[0], 400)
                self.assertFalse((self.root / "build").exists())
                tasks["publish"]["depends_on"] = ["build"]
                manifest.write_text(json.dumps({"tasks": tasks}))
                status, result = self.request("POST", "/api/run", json.dumps(body), headers)
                self.assertEqual((status, result["status"]), (200, "succeeded"))
                self.assertEqual(result["selection"]["tasks"], ["build", "publish"])
                self.assertEqual(result["selection"]["paths"], ["input.txt"])
                self.assertFalse((self.root / "other").exists())
                history = self.request("GET", "/api/state")[1]["runs"][0]
                self.assertEqual(history["selection"], result["selection"])
                empty = self.request("GET", "/api/impact?path=unrelated.txt")[1]
                status, empty_plan = self.request("GET", "/api/plan?" + urlencode({
                    "path": "unrelated.txt", "impact_sha256": empty["selection_sha256"]}))
                self.assertEqual((status, empty_plan["tasks"], empty_plan["schedule"]["waves"]), (200, [], []))
                count = len(self.request("GET", "/api/state")[1]["runs"])
                status, result = self.request("POST", "/api/run", json.dumps({"fresh": True,
                    "impact": {"paths": ["unrelated.txt"]}, "impact_sha256": empty["selection_sha256"]}), headers)
                self.assertEqual((status, result["status"]), (200, "no_tasks"))
                self.assertEqual(len(self.request("GET", "/api/state")[1]["runs"]), count)
                for query, spec, base in (("git=1", {"git": True}, None), ("base=main", {"base": "main"}, "main")):
                    with patch("runledger.dashboard.git_changed_paths", return_value=["input.txt"]) as preview_git, \
                         patch("runledger.impact.git_changed_paths", return_value=["input.txt"]) as run_git:
                        preview = self.request("GET", "/api/impact?" + query)[1]
                        request = {"fresh": True, "impact": spec, "impact_sha256": preview["selection_sha256"]}
                        plan_query = query + "&impact_sha256=" + preview["selection_sha256"] + "&jobs=2"
                        status, plan = self.request("GET", "/api/plan?" + plan_query)
                        self.assertEqual((status, plan["schedule"]["jobs"]), (200, 2))
                        self.assertEqual([task["name"] for task in plan["tasks"]], ["build", "publish"])
                        run_git.return_value = ["unrelated.txt"]
                        self.assertEqual(self.request("POST", "/api/run", json.dumps(request), headers)[0], 400)
                        self.assertEqual(self.request("GET", "/api/plan?" + plan_query)[0], 400)
                        run_git.return_value = ["input.txt"]
                        status, result = self.request("POST", "/api/run", json.dumps(request), headers)
                        self.assertEqual((status, result["status"]), (200, "succeeded"))
                        self.assertTrue(result["selection"]["git"])
                        self.assertEqual(result["selection"]["base"], base)
                        preview_git.assert_called_once_with(self.root, base)
                        run_git.assert_called_with(self.root, base)
            finally:
                server.shutdown()
                thread.join()
                self.server = original

    def test_history_pages_and_status_filter_are_read_only(self):
        runs = storage_path(self.root) / "runs"
        for index in range(35):
            identifier = f"{index:032x}"
            directory = runs / identifier
            directory.mkdir(parents=True)
            write_json(directory / "record.json", {"id": identifier, "status": "failed" if index < 33 else "interrupted",
                       "started_at": f"2026-01-01T00:00:{index:02d}+00:00", "tasks": []})
        status, first = self.request("GET", "/api/state?status=failed")
        self.assertEqual(status, 200)
        self.assertEqual(first["history_page"], {"offset": 0, "size": 30, "has_more": True})
        self.assertEqual(len(first["runs"]), 30)
        self.assertTrue(all(run["status"] == "failed" for run in first["runs"]))
        status, second = self.request("GET", "/api/state?status=failed&offset=30")
        self.assertEqual(status, 200)
        self.assertEqual(len(second["runs"]), 3)
        self.assertFalse(second["history_page"]["has_more"])
        self.assertFalse({r["id"] for r in first["runs"]} & {r["id"] for r in second["runs"]})
        for path in ("/api/state?status=bad", "/api/state?offset=-1", "/api/state?offset=1&offset=2",
                     "/api/state?extra=1", "/api/state?status="):
            self.assertEqual(self.request("GET", path)[0], 400)

    def test_pinned_history_filters_before_pagination_and_handles_invalid_index(self):
        storage = storage_path(self.root)
        pins = {}
        for index in range(35):
            identifier = f"{index:032x}"
            directory = storage / "runs" / identifier
            directory.mkdir(parents=True)
            write_json(directory / "record.json", {"id": identifier, "status": "failed" if index % 2 else "succeeded",
                       "started_at": f"2026-01-01T00:00:{index:02d}+00:00", "tasks": []})
            if index % 3 == 0:
                pins[identifier] = {"pinned_at": "2026-01-01T00:00:00+00:00", "note": f"Baseline {index}"}
        write_json(storage / "pins.json", pins)
        status, state = self.request("GET", "/api/state?pinned=1&status=failed&offset=0")
        self.assertEqual(status, 200)
        self.assertEqual(len(state["runs"]), 6)
        self.assertTrue(all(run["status"] == "failed" and run["pin"] == pins[run["id"]] for run in state["runs"]))
        self.assertFalse(state["pin_error"])
        self.assertEqual(self.request("GET", "/api/state?pinned=0")[0], 400)
        self.assertEqual(self.request("GET", "/api/state?pinned=1&pinned=1")[0], 400)
        (storage / "pins.json").write_text("{", encoding="utf-8")
        status, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(state["pin_error"])
        self.assertEqual(len(state["runs"]), 30)

    def test_doctor_endpoint_is_read_only_and_returns_localized_hints(self):
        manifest = self.root / "doctor.json"
        manifest.write_text(json.dumps({"tasks": {"build": {
            "argv": [sys.executable, "-c", "raise RuntimeError('must not run')"],
            "cwd": "missing", "inputs": ["source"], "env": {"TOKEN": "secret-value"},
        }}}), encoding="utf-8")
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            def request(path):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()
            try:
                status, result = request("/api/doctor")
                self.assertEqual(status, 200)
                self.assertEqual(result["status"], "issues")
                self.assertEqual({issue["code"] for issue in result["issues"]},
                                 {"working_directory_missing", "input_missing"})
                self.assertTrue(all(set(issue["hints"]) == {"en", "es"} for issue in result["issues"]))
                self.assertNotIn("secret-value", json.dumps(result))
                self.assertNotIn("must not run", json.dumps(result))
                self.assertEqual(request("/api/doctor?extra=1")[0], 400)
                (self.root / "missing").mkdir()
                (self.root / "source").write_text("ok")
                self.assertEqual(request("/api/doctor")[1]["status"], "ready")
                manifest.write_text(json.dumps({"tasks": {"build": {
                    "argv": [sys.executable], "input_globs": ["missing/*.csv"],
                }}}), encoding="utf-8")
                warning = request("/api/doctor")[1]
                self.assertEqual(warning["status"], "ready")
                self.assertEqual(warning["warnings"][0]["code"], "input_glob_empty")
                self.assertEqual(set(warning["warnings"][0]["hints"]), {"en", "es"})
                manifest.write_text("{")
                self.assertEqual(request("/api/doctor")[0], 400)
            finally:
                server.shutdown()
                thread.join()
        self.assertFalse((self.root / ".runledger").exists())

    def test_configured_workflow_impact_is_read_only_and_reloads(self):
        manifest = self.root / "workflow.json"
        tasks = {"build": {"argv": ["never-run"], "inputs": ["data.csv"]},
                 "report": {"argv": ["never-run"], "depends_on": ["build"]}}
        manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
        with DashboardServer(("127.0.0.1", 0), root=self.root, workflow_path=manifest) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL})
            thread.start()
            def request(path):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()
            try:
                status, state = request("/api/state")
                self.assertEqual(status, 200)
                self.assertTrue(state["can_analyze"])
                self.assertFalse(state["can_run"])
                status, result = request("/api/impact?path=data.csv")
                self.assertEqual(status, 200)
                self.assertEqual([task["name"] for task in result["tasks"]], ["build", "report"])
                status, result = request("/api/impact?path=workflow.json")
                self.assertEqual(status, 200)
                self.assertTrue(result["workflow_changed"])
                self.assertEqual([task["name"] for task in result["tasks"]], ["build", "report"])
                for path in ("/api/impact", "/api/impact?path=../outside", "/api/impact?git=0",
                             "/api/impact?path=", "/api/impact?extra=1", "/api/impact?base=",
                             "/api/impact?base=main&git=1", "/api/impact?base=main&base=other"):
                    self.assertEqual(request(path)[0], 400)
                with patch("runledger.dashboard.git_changed_paths", return_value=["data.csv"]) as changes:
                    status, result = request("/api/impact?base=main")
                    self.assertEqual(status, 200)
                    self.assertEqual(result["tasks"][0]["name"], "build")
                    changes.assert_called_once_with(self.root, "main")
                tasks["build"]["inputs"] = ["new.csv"]
                manifest.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
                self.assertEqual(request("/api/impact?path=data.csv")[1]["unmatched"], ["data.csv"])
            finally:
                server.shutdown()
                thread.join()
        self.assertFalse((self.root / ".runledger").exists())
        with tempfile.TemporaryDirectory() as other:
            with self.assertRaises(WorkflowError):
                DashboardServer(("127.0.0.1", 0), root=Path(other), workflow_path=manifest)
        self.assertEqual(self.request("POST", "/api/run", '{"fresh":false}')[0], 403)

    def test_refresh_reads_runs_created_after_server_start(self):
        manifest = self.root / "workflow.json"
        manifest.write_text(json.dumps({"tasks": {
            "build": {"argv": [sys.executable, "-c", "print('visible'); open('out', 'w').write('ok')"],
                      "outputs": ["out"], "env": {"SECRET": "private-value"}}
        }}), encoding="utf-8")
        result = run_workflow(load_workflow(manifest))
        status, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["runs"][0]["id"], result["id"])
        self.assertEqual(state["runs"][0]["tasks"][0]["outputs"], ["out"])
        self.assertNotIn("private-value", json.dumps(state))
        self.assertNotIn("argv", json.dumps(state))
        query = urlencode({"run": result["id"], "task": "build", "stream": "stdout"})
        status, logs = self.request("GET", "/api/logs?" + query)
        self.assertEqual(status, 200)
        self.assertEqual(len(logs["streams"]), 1)
        self.assertEqual(logs["streams"][0]["name"], "stdout")
        self.assertEqual(logs["streams"][0]["text"].splitlines(), ["visible"])
        self.assertFalse(logs["streams"][0]["truncated"])

    def test_legacy_task_without_provenance(self):
        record = {"tasks": [{"name": "old", "status": "succeeded", "outputs": {},
                             "provenance": "invalid", "cache": "invalid"}]}
        task = public_run(record)["tasks"][0]
        self.assertIsNone(task["dependencies"])
        self.assertIsNone(task["cache_reason"])

    def test_compare_endpoint_reports_changes_without_environment_values(self):
        source = self.root / "source"
        manifest = self.root / "workflow.json"
        task = {
            "argv": [sys.executable, "-c",
                     "from pathlib import Path; Path('out').write_text(Path('source').read_text())"],
            "inputs": ["source"], "outputs": ["out"], "env": {"TOKEN": "secret-before"},
        }
        source.write_text("one", encoding="utf-8")
        manifest.write_text(json.dumps({"tasks": {"build": task}}), encoding="utf-8")
        first = run_workflow(load_workflow(manifest))
        source.write_text("two", encoding="utf-8")
        task["env"]["TOKEN"] = "secret-after"
        manifest.write_text(json.dumps({"tasks": {"build": task}}), encoding="utf-8")
        second = run_workflow(load_workflow(manifest))
        query = urlencode({"before": first["id"], "after": second["id"]})
        status, result = self.request("GET", "/api/diff?" + query)
        self.assertEqual(status, 200)
        self.assertEqual(result["tasks"][0]["change"], "changed")
        self.assertIn("environment", result["tasks"][0]["fields"])
        self.assertEqual(result["tasks"][0]["paths"]["inputs"], ["source"])
        self.assertNotIn("secret-before", json.dumps(result))
        self.assertNotIn("secret-after", json.dumps(result))
        self.assertEqual(result["timing"]["baseline_id"], first["id"])
        self.assertTrue(result["timing"]["baseline_complete"])
        self.assertIsNotNone(result["timing"]["tasks"][0]["delta_seconds"])
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            connection.request("GET", "/api/diff.md?" + query)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Content-Type"), "text/markdown; charset=utf-8")
            markdown = response.read()
            self.assertEqual(markdown.decode("utf-8"), render_comparison(compare_runs(first["id"], second["id"], self.root)))
            self.assertNotIn(b"secret-before", markdown)
            self.assertNotIn(b"secret-after", markdown)
            connection.request("GET", "/api/diff.md?" + query + "&language=en")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read().decode("utf-8"),
                             render_comparison(compare_runs(first["id"], second["id"], self.root), language="en"))
        finally:
            connection.close()
        for path in ("/api/diff", "/api/diff?before=bad&after=bad",
                     "/api/diff?before=abcd&after=abcd&after=ef01", "/api/diff.md?before=bad",
                     "/api/diff.md?" + query + "&language=fr", "/api/diff.md?" + query + "&language=en&language=es"):
            self.assertEqual(self.request("GET", path)[0], 400)

    def test_invalid_root_is_rejected(self):
        with self.assertRaises(WorkflowError):
            DashboardServer(("127.0.0.1", 0), root=self.root / "missing")
        with self.assertRaises(WorkflowError):
            DashboardServer(("127.0.0.1", 0))


if __name__ == "__main__":
    unittest.main()
