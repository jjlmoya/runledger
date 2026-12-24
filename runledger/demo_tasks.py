"""Deterministic tasks used by the local dashboard demonstration."""

import csv
import json
from pathlib import Path
import statistics
import sys
import time

BUILD = Path("build")


def read_data():
    with Path("measurements.csv").open(newline="", encoding="utf-8") as source:
        rows = [{"service": row["service"], "latency": float(row["latency_ms"])}
                for row in csv.DictReader(source)]
    (BUILD / "data.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Mediciones leidas: {len(rows)}.")


def aggregate():
    rows = json.loads((BUILD / "data.json").read_text(encoding="utf-8"))
    groups = {}
    for row in rows:
        groups.setdefault(row["service"], []).append(row["latency"])
    summary = {name: {"count": len(values), "mean_ms": round(statistics.mean(values), 2)}
               for name, values in sorted(groups.items())}
    (BUILD / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Resumen calculado para {len(summary)} servicios.")


def check_quality():
    rows = json.loads((BUILD / "data.json").read_text(encoding="utf-8"))
    quality = {"samples": len(rows), "valid": all(row["latency"] >= 0 for row in rows)}
    if not quality["valid"]:
        raise ValueError("Hay mediciones negativas")
    (BUILD / "quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    print(f"Calidad validada: {quality['samples']} mediciones.")


def publish_report():
    summary = json.loads((BUILD / "summary.json").read_text(encoding="utf-8"))
    quality = json.loads((BUILD / "quality.json").read_text(encoding="utf-8"))
    lines = ["# Informe de latencia", "", f"Muestras válidas: {quality['samples']}", "",
             "| Servicio | Media (ms) |", "| --- | --- |"]
    lines.extend(f"| {name} | {values['mean_ms']} |" for name, values in summary.items())
    (BUILD / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Informe escrito: build/report.md.")


if __name__ == "__main__":
    BUILD.mkdir(exist_ok=True)
    # Represent a short workload so execution time is visible in the demo.
    time.sleep(0.12)
    {"read_data": read_data, "aggregate": aggregate, "check_quality": check_quality,
     "publish_report": publish_report}[sys.argv[1]]()
