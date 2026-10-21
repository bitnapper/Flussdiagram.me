#!/usr/bin/env python3
"""Repeat isolated full builds with explicit model backend with recorded inputs and no output cleanup."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

import networkx
import pyproj
import shapely

import riverfahrplan
from riverfahrplan.build_cache import file_digest, generator_digest, backend_fingerprint

DEFAULT_IDS = ["Q1644", "Q701512", "Q89992007"]
ROOT = Path(__file__).resolve().parents[1]


def write_report(path, report):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    temporary.replace(path)


def measure(args):
    if Path(riverfahrplan.__file__).resolve() != (ROOT / "src/riverfahrplan/__init__.py").resolve():
        raise ValueError("Python lädt ein anderes Projektpaket; im Checkout pip install -e '.[dev]' ausführen")
    if args.regional_backend == 'native' and args.model_backend != 'native':
        raise ValueError('Native regional selection requires --model-backend native')
    if args.native_worker_reuse and args.regional_backend != 'native':
        raise ValueError('--native-worker-reuse requires --regional-backend native')
    if (not 0 <= args.native_model_batch_size <= 1024 or
            (args.native_model_batch_size and (args.regional_backend != 'native' or args.jobs != 1))):
        raise ValueError('--native-model-batch-size requires 0..1024, native regional backend and jobs=1 when enabled')
    if (not 1 <= args.native_model_workers <= 32 or
            (args.native_model_workers > 1 and not args.native_model_batch_size)):
        raise ValueError('--native-model-workers requires 1..32 and an enabled native model batch')
    if args.native_cache_mib <= 0:
        raise ValueError('Native cache MiB must be positive')
    backend_context = backend_fingerprint({"model":args.model_backend, "structural_qa":args.structural_qa_backend}, args.rust_command)
    backend_context["regional_backend"] = args.regional_backend
    paths = [path.resolve(strict=True) for path in args.pbf_input]
    if any(not path.is_file() or path.stat().st_size == 0 for path in paths):
        raise ValueError("PBF-Dateien müssen vorhanden und nicht leer sein")
    if len(set(paths)) != len(paths):
        raise ValueError("Dieselbe PBF-Datei wurde mehrfach angegeben")
    osmium = shutil.which("osmium")
    if not osmium:
        raise ValueError("osmium fehlt; osmium-tool installieren")
    osmium = Path(osmium).resolve()
    osmium_digest = file_digest(osmium)
    if args.work_dir:
        if args.work_dir.exists():
            raise ValueError("Messverzeichnis existiert bereits; neues Verzeichnis wählen")
        args.work_dir.mkdir(parents=True)
        root = args.work_dir.resolve()
    else:
        base = Path("build/benchmarks")
        base.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="python-", dir=base)).resolve()
    report_path = root / "benchmark.json"
    identities = [] if args.full else (args.wikidata_id or DEFAULT_IDS)
    print(f"Messverzeichnis: {root}\nPBF-Inhalte prüfen …", flush=True)
    stamps = [(p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
    inputs = [{"path": str(p), "bytes": stamp[0], "sha256": file_digest(p)}
              for p, stamp in zip(paths, stamps)]
    code_digest = generator_digest()
    benchmark_digest = file_digest(Path(__file__))
    report = {"schema_version": 1, "backend": args.model_backend, "backends": backend_context, "status": "running",
              "python": platform.python_version(), "python_executable": sys.executable,
              "package_path": str(Path(riverfahrplan.__file__).resolve()),
              "generator_sha256": code_digest, "benchmark_sha256": benchmark_digest,
              "memory_scope": "regional parent only; excludes render workers, native workers and osmium; not total peak RAM",
              "platform": platform.platform(),
              "osmium": {"path": str(osmium), "sha256": osmium_digest},
              "cpu_count": os.cpu_count(), "project_version": riverfahrplan.__version__,
              "versions": {"networkx": networkx.__version__, "pyproj": pyproj.__version__,
                           "shapely": shapely.__version__, "PROJ": pyproj.proj_version_str,
                           "GEOS": shapely.geos_version_string},
              "inputs": inputs, "options": {"jobs": args.jobs, "river_ids": identities,
              "layout_preset": args.layout_preset, "catchments": None,
              "regional_backend": args.regional_backend, "native_cache_mib": args.native_cache_mib,
              "native_worker_reuse": args.native_worker_reuse,
              "native_model_batch_size": args.native_model_batch_size,
              "native_model_workers": args.native_model_workers,
              "structural_qa_backend": args.structural_qa_backend,
              "vertical_scale": "uniform", "standalone_svg": False,
              "incremental": False, "resume": False}, "runs": []}
    write_report(report_path, report)

    def unchanged():
        for p, stamp in zip(paths, stamps):
            if (p.stat().st_size, p.stat().st_mtime_ns) != stamp:
                raise ValueError(f"PBF während der Messung geändert: {p}")
        if file_digest(Path(__file__)) != benchmark_digest:
            raise ValueError("Benchmark-Code während der Messung geändert")
        if generator_digest() != code_digest:
            raise ValueError("Python-Code während der Messung geändert; Vergleich ungültig")
        current_backend = backend_fingerprint({"model":args.model_backend, "structural_qa":args.structural_qa_backend}, args.rust_command)
        current_backend["regional_backend"] = args.regional_backend
        if current_backend != backend_context:
            raise ValueError("Backend oder Worker/Laufzeit während der Messung geändert")
        if file_digest(osmium) != osmium_digest:
            raise ValueError(f"osmium während der Messung geändert: {osmium}")

    try:
        for index in range(1, args.runs+1):
            unchanged()
            output = root / f"run-{index:02d}"
            command = [sys.executable, "-c",
                       "from riverfahrplan.regional import main; raise SystemExit(main())",
                       "--build-engine", "python", "--jobs", str(args.jobs), "--layout-preset", args.layout_preset,
                       "--vertical-scale", "uniform",
                       "--osmium-command", str(osmium),
                       "--output", str(output), "--fail-on-render-error"]
            command.extend(["--regional-backend", args.regional_backend, "--native-cache-mib", str(args.native_cache_mib)])
            command.extend(["--structural-qa-backend",args.structural_qa_backend])
            if args.native_model_workers > 1:
                command.extend(['--native-model-workers', str(args.native_model_workers)])
            if args.native_model_batch_size:
                command.extend(['--native-model-batch-size', str(args.native_model_batch_size)])
            if args.native_worker_reuse:
                command.append("--native-worker-reuse")
            if args.model_backend != "python":
                command.extend(["--model-backend",args.model_backend])
            if args.model_backend != "python" or args.structural_qa_backend != "python":
                command.extend(["--rust-command",str(args.rust_command)])
            for p in paths:
                command.extend(["--pbf-input", str(p)])
            for ident in identities:
                command.extend(["--wikidata-id", ident])
            print(f"Messlauf {index}/{args.runs}: {output}", flush=True)
            started = time.perf_counter()
            completed = subprocess.run(command, check=False)
            entry = {"run": index, "output": str(output), "command": command,
                     "wall_seconds": time.perf_counter()-started, "exit_code": completed.returncode}
            report["runs"].append(entry)
            write_report(report_path, report)
            if completed.returncode:
                raise ValueError(f"Messlauf {index} fehlgeschlagen (Exit {completed.returncode})")
            unchanged()
            metrics = json.loads((output / "build-metrics.json").read_text())
            counts = json.loads((output / "build-report.json").read_text())["summary"]
            if (counts.get("failed_rivers", 0) or metrics.get("reused_rivers", 0)
                    or not counts.get("rendered_rivers", 0)):
                raise ValueError(f"Messlauf {index}: Fehler, wiederverwendete oder keine Diagramme")
            entry.update(counts=counts, actual_jobs=metrics["jobs"],
                         timings={k: v for k, v in metrics.items() if k.endswith("_seconds")
                                  and isinstance(v, (int, float))},
                         phase_totals=metrics.get("river_time_totals", {}),
                         manifest_sha256=file_digest(output / "manifest.json"),
                         parent_peak_rss_mib=metrics.get("parent_peak_rss_mib"))
            if index > 1 and (entry["counts"] != report["runs"][0]["counts"]
                             or entry["actual_jobs"] != report["runs"][0]["actual_jobs"]
                             or entry["manifest_sha256"] != report["runs"][0]["manifest_sha256"]):
                raise ValueError("Gewässerauswahl oder Workerzahl zwischen Messläufen geändert")
            write_report(report_path, report)
        print("Abschluss: PBF-Inhalte erneut prüfen …", flush=True)
        for p, info in zip(paths, inputs):
            if file_digest(p) != info["sha256"]:
                raise ValueError(f"PBF-Inhalt während der Messung geändert: {p}")
        unchanged()
        report["inputs_verified"] = True
        report["status"] = "complete"
        report["median_wall_seconds"] = statistics.median(r["wall_seconds"] for r in report["runs"])
        report["median_timings"] = {k: statistics.median(r["timings"][k] for r in report["runs"])
                                    for k in report["runs"][0]["timings"]}
        write_report(report_path, report)
    except (OSError, ValueError, KeyError, KeyboardInterrupt) as error:
        report.update(status="failed", error=str(error) or "Unterbrochen")
        write_report(report_path, report)
        print(f"Unvollständiger Messbericht: {report_path}", flush=True)
        raise
    print(f"Messbericht: {report_path}\nMedian: {report['median_wall_seconds']:.2f} s", flush=True)
    return report_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pbf-input", type=Path, action="append", required=True)
    parser.add_argument("--model-backend",choices=["python","rust","compare","native"],default="python")
    parser.add_argument("--structural-qa-backend", choices=["python","rust","compare"], default="python")
    parser.add_argument("--regional-backend", choices=["python", "native"], default="python")
    parser.add_argument("--native-cache-mib", type=int, default=2048)
    parser.add_argument("--native-model-workers", type=int, default=1)
    parser.add_argument("--native-model-batch-size", type=int, default=0)
    parser.add_argument("--native-worker-reuse", action="store_true")
    parser.add_argument("--rust-command",type=Path)
    parser.add_argument("--jobs", default="14", help="feste Workerzahl; kein auto")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--work-dir", type=Path, help="neues, noch nicht vorhandenes Messverzeichnis")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--wikidata-id", action="append", help="eigene Auswahl; ersetzt Standardliste")
    selection.add_argument("--full", action="store_true", help="alle Gewässer; deutlich mehr Zeit und Speicher")
    parser.add_argument("--layout-preset", choices=["compact", "wide", "metro"], default="metro")
    args = parser.parse_args(argv)
    try:
        args.jobs = int(args.jobs)
    except ValueError:
        parser.error("Benchmark benötigt eine feste Workerzahl: --jobs N statt auto")
    if args.jobs < 1 or args.runs < 1:
        parser.error("--jobs und --runs müssen positive Ganzzahlen sein")
    try:
        measure(args)
    except (OSError, ValueError, KeyError) as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
