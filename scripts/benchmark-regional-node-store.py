#!/usr/bin/env python3
"""Compare native regional node stores on one ordered OSM PBF (Linux)."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time


EXPERIMENT = "RIVERFAHRPLAN_EXPERIMENT_SORTED_NODES"


def run(args, work, mode):
    output = work / mode
    command = [
        str(args.worker), "--native-build", "--runtime-config", str(args.runtime_config),
        "--pbf-input", str(args.pbf), "--output", str(output),
        "--osmium-command", args.osmium, "--jobs", str(args.jobs),
        "--native-cache-mib", str(args.native_cache_mib),
        "--publication", "--areas", "--waterbodies",
    ]
    if args.river_id:
        for identity in args.river_id:
            command += ["--river-id", identity]
    else:
        command.append("--all-rivers")
    env = os.environ.copy()
    env.pop(EXPERIMENT, None)
    if mode == "sorted":
        env[EXPERIMENT] = "1"
    report_path = work / f"{mode}.json"
    log_path = work / f"{mode}.log"
    print(f"Building {mode}; progress in {log_path}", file=sys.stderr, flush=True)
    started = time.monotonic()
    with report_path.open("wb") as report, log_path.open("wb") as log:
        result = subprocess.run(command, env=env, stdout=report, stderr=log)
    elapsed = time.monotonic() - started
    if result.returncode not in (0, 2):
        raise SystemExit(f"{mode} failed (exit {result.returncode}); see {log_path}")
    peak = index_rss = None
    with log_path.open(encoding="utf-8") as log:
        active = False
        for line in log:
            active |= "experimental sorted node store active" in line
            memory = re.search(r"rss=([\d.]+) MiB, peak_rss=([\d.]+) MiB", line)
            if memory:
                peak = max(peak or 0, float(memory[2]))
                if "regional index ready" in line:
                    index_rss = float(memory[1])
    if active != (mode == "sorted"):
        raise SystemExit(f"{mode}: unexpected node store; see {log_path}")
    report = json.loads(report_path.read_bytes())
    if not report.get("completed") or not report["summary"]["rendered"]:
        raise SystemExit(f"{mode}: no completed river publication; see {report_path}")
    if peak is None or index_rss is None:
        raise SystemExit(f"{mode}: missing Rust process memory diagnostics; see {log_path}")
    return {
        "wall_seconds": elapsed,
        "rust_peak_rss_mib": peak,
        "rss_after_regional_index_mib": index_rss,
        "dataset_counts": report["dataset_counts"],
        "summary": report["summary"],
        "timings": report["timings"],
    }


def published(output):
    rivers = output / "site/rivers"
    return {
        str(path.relative_to(rivers)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in rivers.rglob("*")
        if path.is_file() and path.suffix in {".json", ".geojson", ".svg"}
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("worker", "runtime-config", "pbf", "workdir"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--osmium", default="osmium")
    parser.add_argument("--river-id", action="append", help="restrict rendering; repeatable")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--native-cache-mib", type=int, default=2048)
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("RSS measurement requires Linux")
    args.worker = args.worker.resolve(strict=True)
    args.runtime_config = args.runtime_config.resolve(strict=True)
    args.pbf = args.pbf.resolve(strict=True)
    args.osmium = shutil.which(args.osmium)
    if args.osmium is None:
        parser.error("osmium-tool is required")
    work = args.workdir.resolve()
    work.mkdir()

    results = {mode: run(args, work, mode) for mode in ("hash", "sorted")}
    hashed, sorted_nodes = (published(work / mode) for mode in ("hash", "sorted"))
    mismatches = sorted(path for path in hashed.keys() | sorted_nodes.keys()
                        if hashed.get(path) != sorted_nodes.get(path))
    results["publication"] = {
        "compared_files": len(hashed.keys() | sorted_nodes.keys()),
        "mismatches": len(mismatches),
        "examples": mismatches[:20],
    }
    print(json.dumps(results, indent=2))
    if (not hashed or mismatches
            or results["hash"]["summary"] != results["sorted"]["summary"]
            or results["hash"]["dataset_counts"] != results["sorted"]["dataset_counts"]):
        raise SystemExit("The two regional builds differ; see reports and outputs")


if __name__ == "__main__":
    main()
