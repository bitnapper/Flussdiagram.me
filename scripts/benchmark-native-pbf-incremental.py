#!/usr/bin/env python3
"""Measure an unchanged and a changed PBF build on two independent rivers (Linux)."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET


RIVERS = ("Q12345", "Q12346")
# One fresh measurement process per build: RUSAGE_CHILDREN otherwise keeps
# the maximum across all earlier children. On Linux ru_maxrss is in KiB.
MEASURE = """
import json, resource, subprocess, sys, time
start = time.monotonic()
subprocess.run(sys.argv[1:], check=True, timeout=180)
stats = resource.getrusage(resource.RUSAGE_CHILDREN)
print(json.dumps({"wall_seconds": time.monotonic() - start, "peak_rss_kib": stats.ru_maxrss}),
      file=sys.stderr)
"""


def make_pbf(path, osmium, *, changed, renamed_boundary=False):
    osm = ET.Element("osm", version="0.6")
    for offset, lon in ((0, 10), (100, 13)):
        for index in range(1, 4):
            edited = changed and offset == 0 and index == 2
            ET.SubElement(osm, "node", id=str(offset + index), version="2" if edited else "1",
                          lat=str(51.03 - index * 0.01), lon=str(lon + (0.003 if edited else 0)))
    for node, (lon, lat) in enumerate(
        ((12.98, 50.99), (13.02, 50.99), (13.02, 51.04), (12.98, 51.04)), start=201
    ):
        ET.SubElement(osm, "node", id=str(node), version="1", lon=str(lon), lat=str(lat))
    for offset in (0, 100):
        way = ET.SubElement(osm, "way", id=str(10 + offset), version="1")
        for index in range(1, 4):
            ET.SubElement(way, "nd", ref=str(offset + index))
        ET.SubElement(way, "tag", k="waterway", v="river")
    boundary = ET.SubElement(osm, "way", id="210", version="2" if renamed_boundary else "1")
    for node in (201, 202, 203, 204, 201):
        ET.SubElement(boundary, "nd", ref=str(node))
    for key, value in (("boundary", "administrative"), ("admin_level", "8"),
                       ("name", "Testgebiet Neu" if renamed_boundary else "Testgebiet Alt")):
        ET.SubElement(boundary, "tag", k=key, v=value)
    for index, identity in enumerate(RIVERS):
        offset = index * 100
        relation = ET.SubElement(osm, "relation", id=str(20 + offset), version="1")
        ET.SubElement(relation, "member", type="way", ref=str(10 + offset), role="main_stream")
        for key, value in (("type", "waterway"), ("waterway", "river"),
                           ("name", f"Testfluss {index + 1}"), ("wikidata", identity)):
            ET.SubElement(relation, "tag", k=key, v=value)
    source = path.with_suffix(".osm")
    ET.ElementTree(osm).write(source, encoding="utf-8", xml_declaration=True)
    subprocess.run([osmium, "cat", str(source), "-o", str(path)], check=True, timeout=30)


def build(args, work, name, output, *, incremental=False):
    command = [
        str(args.worker), "--native-build", "--runtime-config", str(args.runtime_config),
        "--pbf-input", str(work / "current.osm.pbf"), "--output", str(output),
        "--osmium-command", args.osmium, "--jobs", "1", "--native-cache-mib", "1024",
        "--publication", "--areas", "--waterbodies",
    ]
    for identity in RIVERS:
        command += ["--river-id", identity]
    if incremental:
        command.append("--incremental")
    result = subprocess.run([sys.executable, "-c", MEASURE, *command],
                            capture_output=True, text=True, timeout=190)
    (work / f"{name}.log").write_text(result.stderr, encoding="utf-8")
    (work / f"{name}.json").write_text(result.stdout, encoding="utf-8")
    if result.returncode:
        raise SystemExit(f"{name} failed; see {work / (name + '.log')}")
    report = json.loads(result.stdout)
    assert report["completed"] and report["summary"]["failed"] == 0, report["summary"]
    return {**json.loads(result.stderr.splitlines()[-1]), "cache": report["cache"],
            "timings": report["timings"],
            "rivers": {row["river_id"]: row["cache_status"] for row in report["rivers"]}}


def artifacts(output, identity):
    folder = output / "site/rivers" / identity
    return {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in ("river.json", f"{identity}.geojson", f"{identity}.svg")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--runtime-config", type=Path, required=True)
    parser.add_argument("--osmium", default="osmium")
    parser.add_argument("--workdir", type=Path, required=True, help="new directory for outputs and logs")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("RSS measurement requires Linux")
    args.worker = args.worker.resolve(strict=True)
    args.runtime_config = args.runtime_config.resolve(strict=True)
    args.osmium = shutil.which(args.osmium)
    if args.osmium is None:
        parser.error("osmium-tool is required")
    work = args.workdir.resolve()
    work.mkdir()
    initial, changed, current = (work / f"{name}.osm.pbf" for name in ("initial", "changed", "current"))
    make_pbf(initial, args.osmium, changed=False)
    make_pbf(changed, args.osmium, changed=True)
    shutil.copyfile(initial, current)

    output = work / "incremental"
    measurements = {"initial": build(args, work, "initial", output)}
    before = {identity: artifacts(output, identity) for identity in RIVERS}
    measurements["unchanged"] = build(args, work, "unchanged", output, incremental=True)
    assert measurements["unchanged"]["cache"]["whole_build_reused"], measurements["unchanged"]
    shutil.copyfile(changed, current)
    measurements["changed"] = build(args, work, "changed", output, incremental=True)
    after = {identity: artifacts(output, identity) for identity in RIVERS}
    clean = work / "clean"
    measurements["changed_clean"] = build(args, work, "changed-clean", clean)
    measurements["published_changes"] = {
        identity: [name for name, digest in after[identity].items()
                   if before[identity][name] != digest]
        for identity in RIVERS
    }
    measurements["incremental_matches_clean"] = all(
        after[identity] == artifacts(clean, identity) for identity in RIVERS)
    assert measurements["changed"]["rivers"] == {
        RIVERS[0]: "rendered", RIVERS[1]: "reused",
    }, measurements["changed"]
    assert f"{RIVERS[0]}.geojson" in measurements["published_changes"][RIVERS[0]], measurements
    assert not measurements["published_changes"][RIVERS[1]], measurements
    assert measurements["incremental_matches_clean"], measurements

    # The unchanged river's model must not retain stale area metadata when
    # the boundary source changes without any river objects changing.
    river = output / "site/rivers" / RIVERS[1] / "river.json"
    assert "Testgebiet Alt" in river.read_text(encoding="utf-8")
    boundary = work / "boundary-changed.osm.pbf"
    make_pbf(boundary, args.osmium, changed=True, renamed_boundary=True)
    shutil.copyfile(boundary, current)
    measurements["boundary_changed"] = build(
        args, work, "boundary-changed", output, incremental=True
    )
    boundary_cache = measurements["boundary_changed"]["cache"]
    assert boundary_cache["rebuilt"] == 0 and boundary_cache["reused"] == 2, boundary_cache
    assert boundary_cache["areas_rechecked"] == 2, boundary_cache
    assert boundary_cache["area_models_updated"] == 1, boundary_cache
    assert "Testgebiet Neu" in river.read_text(encoding="utf-8")
    refreshed = {identity: artifacts(output, identity) for identity in RIVERS}
    for identity in RIVERS:
        for name in (f"{identity}.geojson", f"{identity}.svg"):
            assert refreshed[identity][name] == after[identity][name], (identity, name)
    boundary_clean = work / "boundary-clean"
    measurements["boundary_clean"] = build(args, work, "boundary-clean", boundary_clean)
    measurements["area_refresh_matches_clean"] = all(
        refreshed[identity] == artifacts(boundary_clean, identity) for identity in RIVERS
    )
    assert measurements["area_refresh_matches_clean"], measurements
    print(json.dumps(measurements, indent=2))


if __name__ == "__main__":
    main()
