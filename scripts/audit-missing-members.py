#!/usr/bin/env python3
"""Check missing waterway relation members against the original regional PBFs."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


OSM_PREFIX = {"node": "n", "way": "w", "relation": "r"}
OPL_ID = re.compile(r"^([nwr])(\d+)(?=\s|$)")


def missing_members(report):
    cases = defaultdict(set)
    for finding in report.get("qa", {}).get("findings", []):
        if finding.get("code") != "missing_main_relation_members":
            continue
        details = finding.get("details") or {}
        members = details.get("members")
        if members is None:
            members = [
                {"object_type": "way", "osm_id": way_id}
                for way_id in details.get("way_ids", [])
            ]
        key = (finding.get("wikidata_id"), finding.get("osm_id"))
        for member in members:
            kind = member.get("object_type")
            osm_id = member.get("osm_id")
            if kind in OSM_PREFIX and isinstance(osm_id, int) and osm_id > 0:
                cases[key].add(f"{OSM_PREFIX[kind]}{osm_id}")
    return {key: ids for key, ids in cases.items() if ids}


def find_in_pbf(osmium, pbf, ids_file, requested):
    found = set()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            [osmium, "getid", "--no-progress", "-f", "opl", "-i", str(ids_file), str(pbf)],
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
        )
        try:
            assert process.stdout is not None
            for line in process.stdout:
                match = OPL_ID.match(line)
                if match:
                    osm_id = f"{match[1]}{match[2]}"
                    if osm_id in requested:
                        found.add(osm_id)
        finally:
            if process.stdout is not None:
                process.stdout.close()
        return_code = process.wait()
        if return_code:
            errors.seek(0)
            detail = errors.read().decode("utf-8", errors="replace").strip()
            # getid also returns 1 when any requested ID is absent. That is
            # expected when checking each regional PBF against all IDs.
            if return_code == 1 and not detail:
                return found
            raise RuntimeError(
                f"osmium getid failed for {pbf} (exit {return_code}): "
                + (detail[-2000:] if detail else "no error message")
            )
    return found


def audit(report, pbfs, osmium):
    expected = Counter(Path(source).name for source in report.get("sources", []))
    actual = Counter(pbf.name for pbf in pbfs)
    if expected != actual:
        raise ValueError(
            f"PBF names do not match build-report.json: expected {dict(expected)}, "
            f"received {dict(actual)}"
        )
    cases = missing_members(report)
    missing_ids = set().union(*cases.values()) if cases else set()
    # The report inspected these existing relations. Look them up as positive
    # controls so an all-zero result cannot hide an invalid PBF or OPL parser.
    control_ids = {
        f"r{relation_id}" for _, relation_id in cases
        if isinstance(relation_id, int) and relation_id > 0
    }
    requested = missing_ids | control_ids
    locations = defaultdict(list)
    if requested:
        with tempfile.TemporaryDirectory() as directory:
            ids_file = Path(directory) / "ids.txt"
            ids_file.write_text("\n".join(sorted(requested)) + "\n", encoding="ascii")
            for pbf in pbfs:
                for osm_id in find_in_pbf(osmium, pbf, ids_file, requested):
                    locations[osm_id].append(pbf.name)
    controls_found = {osm_id for osm_id in control_ids if locations[osm_id]}
    if control_ids and not controls_found:
        raise RuntimeError(
            "No known relation IDs from the build report were found in the PBFs; "
            "check the PBF files and osmium output before trusting zero matches"
        )

    names = {river["wikidata_id"]: river.get("name") for river in report.get("rivers", [])}
    entries = []
    for (qid, relation_id), ids in sorted(cases.items(), key=lambda item: (item[0][0] or "", item[0][1] or 0)):
        present = sorted(osm_id for osm_id in ids if locations[osm_id])
        absent = sorted(ids - set(present))
        entries.append({
            "wikidata_id": qid,
            "name": names.get(qid),
            "relation_id": relation_id,
            "present_in_source": {osm_id: sorted(locations[osm_id]) for osm_id in present},
            "absent_from_sources": absent,
        })
    present_ids = {osm_id for osm_id in missing_ids if locations[osm_id]}
    return {
        "sources": [pbf.name for pbf in pbfs],
        "summary": {
            "affected_rivers": len({entry["wikidata_id"] for entry in entries}),
            "missing_members": len(missing_ids),
            "present_in_source": len(present_ids),
            "absent_from_sources": len(missing_ids - present_ids),
            "control_relations_found": len(controls_found),
            "rivers_with_present_members": len({
                entry["wikidata_id"] for entry in entries if entry["present_in_source"]
            }),
        },
        "rivers": entries,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--pbf-input", type=Path, action="append", required=True)
    parser.add_argument("--osmium-command", default="osmium")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        for pbf in args.pbf_input:
            if not pbf.is_file():
                raise FileNotFoundError(pbf)
        result = audit(report, args.pbf_input, args.osmium_command)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    summary = result["summary"]
    print(f"{summary['affected_rivers']} rivers, {summary['missing_members']} distinct missing members: "
          f"{summary['present_in_source']} found in source PBFs, "
          f"{summary['absent_from_sources']} absent from source PBFs.")
    print(f"Audit: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
