#!/usr/bin/env python3
"""Diagnose late native tile staging remnants on one or more filesystems."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from flussdiagramme.catalogue_tiles import write_web_catalogue
from flussdiagramme.worker_session import RustWorkerSession


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observe(report, stage):
    observations = []
    reference = report.get("reference_artifacts")
    for run in report["runs"]:
        output = Path(run["output"])
        files = [output / "web-index.json", *sorted((output / "catalogue-tiles").glob("*.geojson"))]
        published = {str(p.relative_to(output)): sha256(p) for p in files if p.is_file()}
        if reference is None and run["completed"]:
            reference = report["reference_artifacts"] = published
        differences = [] if not run["completed"] or reference is None else sorted(
            name for name in reference.keys() | published.keys()
            if reference.get(name) != published.get(name)
        )
        remnants = []
        for directory in sorted(output.glob(".flussdiagramme-*")):
            if not directory.exists():
                continue
            records = []
            for path in sorted(directory.rglob("*")):
                if path.is_file() or path.is_symlink():
                    name = str(path.relative_to(directory))
                    digest = None if path.is_symlink() else sha256(path)
                    records.append({"path": name, "sha256": digest,
                                    "matches_published": digest is not None and published.get(name) == digest})
            remnants.append({"path": str(directory.relative_to(output)), "files": records})
        observations.append({"output": str(output), "completed": run["completed"],
                             "published_files": len(published), "artifact_differences": differences,
                             "temporary_directories": remnants})
    report["observations"].append({"stage": stage, "outputs": observations})


def status(report):
    if report["errors"]:
        return 2
    return int(any(output["artifact_differences"] or output["temporary_directories"]
                   for observation in report["observations"] for output in observation["outputs"]))


def save(report, path):
    report["exit_code"] = status(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(args, report):
    catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    report["inputs"] = {"catalogue": {"path": str(args.catalogue.resolve()), "sha256": sha256(args.catalogue)},
                        "manifest": {"path": str(args.manifest.resolve()), "sha256": sha256(args.manifest)},
                        "worker": {"path": str(args.rust_command.resolve()), "sha256": sha256(args.rust_command)}}
    # Each root gets fresh outputs and its own persistent worker. Existing build
    # directories are never reused, removed, or repaired by this diagnostic.
    for root in args.output_root:
        root = root.resolve()
        root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="flussdiagramme-tile-check-", dir=root))
        report["work_directories"].append(str(work))
        save(report, args.report)
        with RustWorkerSession(args.rust_command.resolve()) as session:
            for iteration in range(args.repeat):
                output = work / f"run-{iteration + 1}"
                record = {"output": str(output), "completed": False}
                report["runs"].append(record)
                save(report, args.report)
                write_web_catalogue(catalogue, manifest, output, backend="rust", rust_command=session)
                record["completed"] = True
                observe(report, f"after-write:{output}")
                save(report, args.report)
        observe(report, f"after-worker-close:{work}")
        save(report, args.report)
    observe(report, "end-of-run")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run", help="write fresh native tiles and inspect cleanup at several boundaries")
    start.add_argument("--catalogue", type=Path, required=True)
    start.add_argument("--manifest", type=Path, required=True)
    start.add_argument("--rust-command", type=Path, required=True)
    start.add_argument("--output-root", type=Path, action="append", required=True,
                       help="parent for a fresh diagnostic directory; repeat to compare filesystems")
    start.add_argument("--repeat", type=int, default=3)
    start.add_argument("--report", type=Path, required=True)
    later = commands.add_parser("inspect", help="inspect the same outputs later, without starting a worker")
    later.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "run" and args.repeat < 2:
        parser.error("--repeat must be at least 2 to detect late remnants")
    if args.command == "run":
        if args.report.exists():
            parser.error("report already exists; use inspect or a fresh report path")
        report = {"schema_version": 1, "work_directories": [], "runs": [], "observations": [], "errors": []}
    else:
        try:
            report = json.loads(args.report.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            parser.error(f"cannot read report: {error}")
        if (type(report) is not dict or report.get("schema_version") != 1
                or any(type(report.get(key)) is not list for key in ("runs", "observations", "errors"))):
            parser.error("unsupported report schema or structure")
    try:
        if args.command == "run":
            run(args, report)
        else:
            observe(report, "later-inspection")
    except (OSError, ValueError, TypeError, KeyError) as error:
        report["errors"].append({"type": type(error).__name__, "message": str(error)})
    save(report, args.report)
    print(f"Tile cleanup diagnostic: exit {report['exit_code']}; report: {args.report.resolve()}")
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
