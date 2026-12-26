"""Build a deployment manifest from two independent service definitions."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def component(name):
    field = {"api": "routes", "worker": "queues"}[name]
    source = read_json(Path.cwd() / "component.json")
    if not isinstance(source, dict):
        raise ValueError(f"{name} requires a JSON object")
    values = source.get(field)
    if (set(source) != {field} or not isinstance(values, list) or not values
            or any(not isinstance(value, str) or not value for value in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"{name} requires a nonempty list of unique {field}")
    write_json(ROOT / "build" / f"{name}.json", {"service": name, field: sorted(values)})


def deploy():
    services = [read_json(ROOT / "build" / f"{name}.json") for name in ("api", "worker")]
    write_json(ROOT / "build" / "deployment.json", {"services": services})


if __name__ == "__main__":
    if sys.argv[1:] == ["deploy"]:
        deploy()
    elif len(sys.argv) == 3 and sys.argv[1] == "component" and sys.argv[2] in ("api", "worker"):
        component(sys.argv[2])
    else:
        raise SystemExit("Usage: build.py component api|worker or build.py deploy")
