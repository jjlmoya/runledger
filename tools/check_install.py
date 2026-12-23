"""Smoke-test the installed console script from outside the source tree."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def main() -> None:
    executable = Path(sysconfig.get_path("scripts")) / ("runledger.exe" if os.name == "nt" else "runledger")
    if not executable.is_file():
        raise SystemExit(f"No se encuentra el ejecutable instalado: {executable}")

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    with tempfile.TemporaryDirectory(prefix="runledger-install-") as temporary:
        root = Path(temporary)

        def invoke(*args: str) -> object:
            result = subprocess.run([str(executable), *args], cwd=root, env=env,
                                    capture_output=True, text=True, encoding="utf-8")
            if result.returncode:
                raise RuntimeError(f"{args}: {result.stderr or result.stdout}")
            return json.loads(result.stdout)

        schema = invoke("schema")
        if not isinstance(schema, dict) or "tasks" not in schema.get("properties", {}):
            raise AssertionError("Esquema instalado inválido")
        workflow = {"tasks": {"write": {
            "argv": [sys.executable, "-c", "from pathlib import Path; Path('out.txt').write_text('ok')"],
            "outputs": ["out.txt"], "cache": True,
        }}}
        (root / "workflow.json").write_text(json.dumps(workflow), encoding="utf-8")
        validation = invoke("validate", "workflow.json", "--json")
        first = invoke("run", "workflow.json", "--json")
        second = invoke("run", "workflow.json", "--json")
        if validation["valid"] is not True or first["tasks"][0]["status"] != "succeeded":
            raise AssertionError("La ejecución instalada falló")
        if second["tasks"][0]["status"] != "cached" or (root / "out.txt").read_text() != "ok":
            raise AssertionError("La caché instalada falló")
        verified = invoke("verify", second["id"], "--json")
        difference = invoke("diff", first["id"], second["id"], "--json")
        if verified["status"] != "verified" or len(difference["tasks"]) != 1:
            raise AssertionError("La verificación instalada falló")
    print("Instalación verificada")


if __name__ == "__main__":
    main()
