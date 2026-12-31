"""Start the example dashboard for a Codespace or a local dev container."""

import argparse
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def forwarded_origin(port: int) -> str | None:
    name = os.environ.get("CODESPACE_NAME")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
    if not name and not domain:
        return None
    if not name or not domain:
        raise ValueError("Both Codespaces forwarding variables must be set")
    sys.path.insert(0, str(ROOT))
    from runledger.dashboard import dashboard_origin
    return dashboard_origin(f"https://{name}-{port}.{domain}")


def dashboard_ready(port: int, origin: str | None) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    headers = {"Host": origin.removeprefix("https://"), "Origin": origin} if origin else {}
    try:
        connection.request("GET", "/api/state", headers=headers)
        response = connection.getresponse()
        state = json.loads(response.read())
        return response.status == 200 and state.get("project") == "basic" and state.get("can_run") is True
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def port_in_use(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--foreground", action="store_true", help="Keep the dashboard in the foreground")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        origin = forwarded_origin(args.port)
    except ValueError as exc:
        parser.error(str(exc))
    if port_in_use(args.port):
        if dashboard_ready(args.port, origin):
            print(f"Runledger dashboard already available on port {args.port}")
            return 0
        parser.error(f"port {args.port} is occupied by another service or an incompatible dashboard")

    subprocess.run([sys.executable, "-m", "runledger", "run", "examples/basic/workflow.json", "report", "--language", "en"],
                   cwd=ROOT, check=True)
    command = [sys.executable, "-m", "runledger", "dashboard", "--workflow", "examples/basic/workflow.json",
               "--allow-run", "--port", str(args.port), "--no-browser"]
    if origin:
        command.extend(["--allowed-origin", origin])
    if args.foreground:
        os.chdir(ROOT)
        os.execv(sys.executable, command)

    state_dir = ROOT / ".runledger" / "codespace"
    state_dir.mkdir(parents=True, exist_ok=True)
    log_path = state_dir / "dashboard.log"
    with log_path.open("ab") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process.poll() is None:
        if dashboard_ready(args.port, origin):
            (state_dir / "dashboard.pid").write_text(f"{process.pid}\n", encoding="utf-8")
            print(f"Runledger dashboard ready on port {args.port}. Log: {log_path}")
            return 0
        time.sleep(0.2)
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=5)
    raise SystemExit(f"Dashboard failed to start. See {log_path}")


if __name__ == "__main__":
    raise SystemExit(main())
