"""Smoke-test the installed console script from outside the source tree."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
from xml.etree import ElementTree as ET


def main() -> None:
    executable = Path(sysconfig.get_path("scripts")) / ("runledger.exe" if os.name == "nt" else "runledger")
    if not executable.is_file():
        raise SystemExit(f"No se encuentra el ejecutable instalado: {executable}")

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PATH"] = str(executable.parent) + os.pathsep + env.get("PATH", os.defpath)
    with tempfile.TemporaryDirectory(prefix="runledger-install-") as temporary:
        root = Path(temporary)

        def invoke(*args: str, environment: dict[str, str] | None = None) -> object:
            result = subprocess.run([str(executable), *args], cwd=root, env=environment or env,
                                    capture_output=True, text=True, encoding="utf-8")
            if result.returncode:
                raise RuntimeError(f"{args}: {result.stderr or result.stdout}")
            return json.loads(result.stdout)

        preview = invoke("init", "preview-project", "--template", "inventory", "--dry-run", "--json")
        if not preview["dry_run"] or "tasks" not in preview["workflow"] or (root / "preview-project").exists():
            raise AssertionError("La vista previa de inicialización instalada falló")
        (root / "metrics.csv").write_text("service,latency\napi,12\nworker,25\n", encoding="utf-8")
        inspection = invoke("csv", "inspect", "metrics.csv", "--json")
        if [column["observed_type"] for column in inspection["columns"]] != ["text", "numeric"]:
            raise AssertionError("La inspección CSV instalada falló")
        separated = root / "separated"
        separated.mkdir()
        (separated / "metrics.csv").write_text("service;latency\napi;12\nworker;25\n", encoding="utf-8")
        inspection = invoke("csv", "inspect", "separated/metrics.csv", "--delimiter", "semicolon", "--json")
        if [column["name"] for column in inspection["columns"]] != ["service", "latency"]:
            raise AssertionError("La inspección CSV con punto y coma falló")
        invoke("init", "separated", "--csv", "metrics.csv", "--delimiter", "semicolon",
               "--group-by", "service", "--sum-column", "latency", "--json")
        separated_run = invoke("run", "separated/workflow.json", "report", "--json")
        if (separated_run["status"] != "succeeded"
                or "| api | 1 | 12 |" not in (separated / "build/report.md").read_text(encoding="utf-8")):
            raise AssertionError("El informe CSV con punto y coma falló")
        assets_check = subprocess.run([
            sys.executable, "-c",
            "from importlib.resources import files; "
            "p=files('runledger').joinpath('dashboard_assets'); "
            "assert all(p.joinpath(n).is_file() for n in ('index.html','dashboard.css','dashboard.js')); "
            "assert files('runledger').joinpath('demo_tasks.py').is_file()",
        ], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
        if assets_check.returncode:
            raise RuntimeError(f"Recursos del panel ausentes: {assets_check.stderr}")
        schema = invoke("schema")
        if not isinstance(schema, dict) or "tasks" not in schema.get("properties", {}):
            raise AssertionError("Esquema instalado inválido")
        event_schema = invoke("schema", "--events")
        if event_schema.get("title") != "Runledger lifecycle event v1":
            raise AssertionError("Esquema de eventos instalado inválido")
        if invoke("schema", "--watch").get("title") != "Runledger watch event v1":
            raise AssertionError("Esquema de seguimiento instalado inválido")
        workflow = {"tasks": {"write": {
            "argv": [sys.executable, "-c",
                     "from pathlib import Path; Path('out.txt').write_text('ok'); print('generated')"],
            "outputs": ["out.txt"], "cache": True,
        }}}
        (root / "workflow.json").write_text(json.dumps(workflow), encoding="utf-8")
        validation = invoke("validate", "workflow.json", "--json")
        first = invoke("run", "workflow.json", "--json")
        second = invoke("run", "workflow.json", "--json")
        logs = subprocess.run([str(executable), "logs", first["id"], "write"], cwd=root, env=env,
                              capture_output=True, text=True, encoding="utf-8")
        if validation["valid"] is not True or first["tasks"][0]["status"] != "succeeded":
            raise AssertionError("La ejecución instalada falló")
        if second["tasks"][0]["status"] != "cached" or (root / "out.txt").read_text() != "ok":
            raise AssertionError("La caché instalada falló")
        verified = invoke("verify", second["id"], "--json")
        difference = invoke("diff", first["id"], second["id"], "--json")
        audit = invoke("audit", "--json")
        report = subprocess.run([str(executable), "report", second["id"]], cwd=root, env=env,
                                capture_output=True, text=True, encoding="utf-8")
        (root / "out.txt").unlink()
        preview = invoke("preview", "workflow.json", "--restore", "--json")
        if (verified["status"] != "verified" or len(difference["tasks"]) != 1
                or audit["status"] != "ok" or audit["counts"]["runs"] != 2
                or logs.returncode or "generated" not in logs.stdout
                or report.returncode or second["id"] not in report.stdout
                or preview[0]["status"] != "restorable" or (root / "out.txt").exists()):
            raise AssertionError("La verificación instalada falló")
        starter = invoke("init", "starter", "--json")
        # A console script can run without a separate `python` command on PATH.
        isolated = {**env, "PATH": str(root / "no-tools"), "PYTHONIOENCODING": "utf-8"}
        starter_run = invoke("run", "starter/workflow.json", "report", "--json", environment=isolated)
        starter_cached = invoke("run", "starter/workflow.json", "report", "--json", environment=isolated)
        english = subprocess.run([str(executable), "run", "starter/workflow.json", "report", "--language", "en", "--explain"],
                                 cwd=root, env=isolated, capture_output=True, text=True, encoding="utf-8", check=True)
        if ("workflow.json" not in starter["files"] or starter_run["status"] != "succeeded"
                or any(task["status"] != "cached" for task in starter_cached["tasks"])
                or not (root / "starter/build/report.md").is_file()
                or "Cache: Reused verified result" not in english.stdout):
            raise AssertionError("El proyecto inicial instalado falló")
        recovery = invoke("init", "recovery", "--template", "failure-recovery", "--json")
        if "rules.json" not in recovery["files"]:
            raise AssertionError("La plantilla de recuperación instalada está incompleta")
        failure = subprocess.run([str(executable), "run", "recovery/workflow.json", "--keep-going", "--json"],
                                 cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
        failed = json.loads(failure.stdout)
        if failure.returncode != 1 or failed["status"] != "failed":
            raise AssertionError("El fallo de la plantilla instalada no se reprodujo")
        (root / "recovery/rules.json").write_text('{"maximum_units": 20}\n', encoding="utf-8")
        resumed = invoke("run", "recovery/workflow.json", "--resume", failed["id"], "--json")
        if resumed["status"] != "succeeded" or not (root / "recovery/build/report.md").is_file():
            raise AssertionError("La recuperación de la plantilla instalada falló")
        inventory = invoke("init", "inventory", "--template", "inventory", "--json")
        if "receipts/drafts/unapproved.csv" not in inventory["files"]:
            raise AssertionError("La plantilla de inventario instalada está incompleta")
        inventory_run = invoke("run", "inventory/workflow.json", "report", "--json")
        inventory_cached = invoke("run", "inventory/workflow.json", "report", "--json")
        if (inventory_run["status"] != "succeeded" or
                any(task["status"] != "cached" for task in inventory_cached["tasks"]) or
                not (root / "inventory/build/report.md").is_file()):
            raise AssertionError("La plantilla de inventario instalada falló")
        csv_project = root / "own-csv"
        csv_project.mkdir()
        (csv_project / "sales.csv").write_text("region,amount\nNorth,0.1\nNorth,0.2\n", encoding="utf-8")
        invoke("init", "own-csv", "--csv", "sales.csv", "--group-by", "region", "--sum-column", "amount", "--json")
        csv_run = invoke("run", "own-csv/workflow.json", "report", "--json")
        csv_cached = invoke("run", "own-csv/workflow.json", "report", "--json")
        if (csv_run["status"] != "succeeded" or any(task["status"] != "cached" for task in csv_cached["tasks"])
                or "| North | 2 | 0.3 |" not in (csv_project / "build/report.md").read_text(encoding="utf-8")):
            raise AssertionError("El informe CSV instalado falló")
        directory_project = root / "directory-csv"
        exports = directory_project / "exports"
        exports.mkdir(parents=True)
        (exports / "first.csv").write_text("region,amount\nNorth,1\n", encoding="utf-8")
        invoke("init", "directory-csv", "--csv-directory", "exports", "--group-by", "region",
               "--sum-column", "amount", "--json")
        invoke("run", "directory-csv/workflow.json", "report", "--json")
        (exports / "second.csv").write_text("region,amount\nNorth,2\n", encoding="utf-8")
        rebuilt = invoke("run", "directory-csv/workflow.json", "report", "--json")
        if (any(task["status"] != "succeeded" for task in rebuilt["tasks"]) or
                "| North | 2 | 3 |" not in (directory_project / "build/report.md").read_text(encoding="utf-8")):
            raise AssertionError("El informe de directorio CSV instalado falló")
        glob_project = root / "glob-csv"
        nested = glob_project / "exports/region"
        nested.mkdir(parents=True)
        (nested / "day.csv").write_text("region,amount\nNorth,1\n", encoding="utf-8")
        (nested / "drafts").mkdir()
        (nested / "drafts/skip.csv").write_text("invalid\n", encoding="utf-8")
        invoke("init", "glob-csv", "--csv-glob", "exports/**/*.csv", "--exclude-glob", "exports/**/drafts/**",
               "--group-by", "region", "--sum-column", "amount", "--json")
        invoke("run", "glob-csv/workflow.json", "report", "--json")
        (nested / "new.csv").write_text("region,amount\nNorth,2\n", encoding="utf-8")
        glob_run = invoke("run", "glob-csv/workflow.json", "report", "--json")
        if (any(task["status"] != "succeeded" for task in glob_run["tasks"]) or
                "| North | 2 | 3 |" not in (glob_project / "build/report.md").read_text(encoding="utf-8")):
            raise AssertionError("El informe CSV con patrones instalado falló")
        existing = root / "existing"
        existing.mkdir()
        (existing / "copy.py").write_text(
            "from pathlib import Path\nPath('out.txt').write_text(Path('input.txt').read_text())\n", encoding="utf-8")
        (existing / "input.txt").write_text("hello", encoding="utf-8")
        created = invoke("init", "existing", "--script", "copy.py", "--input", "input.txt", "--output", "out.txt",
                         "--input-glob", "data/**/*.csv", "--exclude-glob", "data/drafts/**", "--pass-env", "PATH", "--json")
        script_run = invoke("run", "existing/workflow.json", "--json")
        script_cached = invoke("run", "existing/workflow.json", "--json")
        if (created["files"] != ["workflow.json"] or script_run["tasks"][0]["status"] != "succeeded"
                or script_cached["tasks"][0]["status"] != "cached" or (existing / "out.txt").read_text() != "hello"):
            raise AssertionError("La inicialización de un script existente falló")
        (existing / "finish.py").write_text(
            "from pathlib import Path\nPath('final.txt').write_text(Path('out.txt').read_text())\n", encoding="utf-8")
        added = invoke("task", "add", "existing/workflow.json", "finish", "--script", "finish.py",
                       "--input", "out.txt", "--output", "final.txt", "--depends-on", "run",
                       "--input-glob", "data/**/*.csv", "--pass-env", "PATH", "--json")
        combined = invoke("run", "existing/workflow.json", "--json")
        if added["task"] != "finish" or combined["status"] != "succeeded" or (existing / "final.txt").read_text() != "hello":
            raise AssertionError("La tarea añadida al flujo instalado falló")
        (existing / "requirements.txt").write_text("# No external dependencies\n", encoding="utf-8")
        ci = invoke("ci", "init", "existing/workflow.json", "--target", "finish",
                    "--requirements", "existing/requirements.txt", "--json")
        ci_file = root / ".github/workflows/runledger.yml"
        if (ci["file"] != ".github/workflows/runledger.yml" or not ci_file.is_file()
                or 'targets: "finish"' not in ci_file.read_text(encoding="utf-8")
                or ci["requirements"] != "existing/requirements.txt"):
            raise AssertionError("La integración de GitHub Actions instalada falló")
        event_run = subprocess.run([str(executable), "run", "starter/workflow.json", "--events"],
                                   cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", check=True)
        events = [json.loads(line) for line in event_run.stdout.splitlines()]
        if events[0]["event"] != "run_started" or events[-1]["status"] != "succeeded":
            raise AssertionError("Los eventos de la instalación fallaron")
        replay = subprocess.run([str(executable), "events", events[-1]["run_id"], "--root", "starter"],
                                cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", check=True)
        if [json.loads(line) for line in replay.stdout.splitlines()] != events:
            raise AssertionError("El historial de eventos instalado no coincide")
        exported = invoke("bundle", "export", events[-1]["run_id"], "run.zip", "--root", "starter", "--json")
        verified_bundle = invoke("bundle", "verify", "run.zip", "--json")
        if exported["run_id"] != verified_bundle["run_id"] or verified_bundle["status"] != "verified":
            raise AssertionError("El paquete instalado no se pudo verificar")
        junit = subprocess.run([str(executable), "report", events[-1]["run_id"], "--root", "starter", "--junit"],
                               cwd=root, env=env, capture_output=True, check=True)
        suite = ET.fromstring(junit.stdout).find("testsuite")
        if suite is None or int(suite.attrib["tests"]) < 1 or suite.attrib["failures"] != "0":
            raise AssertionError("El informe JUnit instalado no es válido")
    print("Instalación verificada")


if __name__ == "__main__":
    main()
