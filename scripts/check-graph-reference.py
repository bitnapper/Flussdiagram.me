#!/usr/bin/env python3
"""Offline graph/model reference corpus for the first Rust migration boundary."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import time
from importlib.metadata import version

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
CASES = [
    ("simple", "simple_river.json", "QTEST", False),
    ("side_stream", "multiway_side_stream.json", "QTEST", False),
    ("osm_relation", "multiway_side_stream.json", "R901", False),
    ("rhumekanal", "rhumekanal_terminal_connections.json", "Q141637948", False),
    ("rhumekanal_old", "rhumekanal_terminal_connections.json", "W202939662", True),
    ("muehlengraben", "muehlengraben_terminal_and_lake.json", "Q89992007", False),
    ("edge_cases", "graph_contract_edges.json", "R100", False),
    ("equal_paths", "graph_contract_edges.json", "R100", False),
]


def load_case(filename, old_canal=False):
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES / filename).read_text()))
    if old_canal:
        # Same documented reconstruction as test_terminal_connections.py.
        del dataset.relations[21484910]
        for ident in (323027049, 323027051, 323027052, 323027053):
            dataset.ways[ident].node_ids.reverse()
    return dataset


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def snapshot(dataset, river_id, include_model=True, *, backend="python", path_backend="python", stem_backend="python", events_backend="python", projection_backend="python", crossings_backend="python", structure_backend="python", dam_backend="python", passages_backend="python", polygons_backend="python", waterbodies_backend="python", sources_backend="python", connections_backend="python", donor_backend="python", context_backend="python", side_paths_backend="python", topology_backend="python", groups_backend="python", side_metadata_backend="python", side_routes_backend="python", underground_backend="python", underground_flags_backend="python", transfers_backend="python", direct_branches_backend="python", side_features_backend="python", canal_backend="python", finalize_backend="python", rust_command=None):
    result = build_graph(dataset, river_id, backend=backend, rust_command=rust_command)
    # The frozen artifact compares set values; compare mode also verifies
    # their iteration. Node and adjacency order can resolve equal scores.
    output = {
        "graph": {
            "node_order": list(result.graph.nodes),
            "edges": sorted([
                {"nodes": sorted((a, b)), "length_m": data["length_m"],
                 "way_ids": sorted(data["way_ids"]), "is_main": data["is_main"]}
                for a, b, data in result.graph.edges(data=True)
            ], key=lambda edge: edge["nodes"]),
            "directed_votes": sorted([
                {"nodes": [a, b], "votes": data["votes"]}
                for a, b, data in result.directed_votes.edges(data=True)
            ], key=lambda edge: edge["nodes"]),
            "main_way_ids": sorted(result.main_way_ids),
            "main_edge_keys": sorted(map(list, result.main_edge_keys)),
        },
    }
    if include_model:
        output["model"] = build_river_model(dataset, result, river_id,
            path_backend=path_backend, stem_backend=stem_backend, events_backend=events_backend, projection_backend=projection_backend, crossings_backend=crossings_backend, structure_backend=structure_backend, dam_backend=dam_backend, passages_backend=passages_backend, polygons_backend=polygons_backend, waterbodies_backend=waterbodies_backend, sources_backend=sources_backend, connections_backend=connections_backend, donor_backend=donor_backend, context_backend=context_backend, side_paths_backend=side_paths_backend, topology_backend=topology_backend, groups_backend=groups_backend, side_metadata_backend=side_metadata_backend, side_routes_backend=side_routes_backend, underground_backend=underground_backend, underground_flags_backend=underground_flags_backend, transfers_backend=transfers_backend, direct_branches_backend=direct_branches_backend, side_features_backend=side_features_backend, canal_backend=canal_backend, finalize_backend=finalize_backend, rust_command=rust_command).as_dict()
    return output


def differences(expected, actual, path="", field=None):
    """No sorting of semantic lists and no tolerance for integer identities."""
    if type(expected) is not type(actual):
        return [f"{path}: type {type(expected).__name__} != {type(actual).__name__}"]
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return [f"{path}: missing keys {sorted(expected.keys()-actual.keys())}; "
                    f"unexpected keys {sorted(actual.keys()-expected.keys())}"]
        return [d for key in expected for d in
                differences(expected[key], actual[key], f"{path}/{key}", key)]
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} != {len(actual)}"]
        return [d for index, (a, b) in enumerate(zip(expected, actual)) for d in
                differences(a, b, f"{path}/{index}", field)]
    if isinstance(expected, float):
        if not math.isfinite(expected) or not math.isfinite(actual):
            return [f"{path}: non-finite measurement"]
        kilometer_measurement = (
            field in {"km", "matched_km_range", "underground_main_sections"}
            or (field or "").endswith("_km")
        )
        tolerance = 1e-6 if field == "length_m" else (1e-9 if kilometer_measurement else 0)
        if math.isfinite(expected) and math.isfinite(actual) and abs(expected-actual) <= tolerance:
            return []
    return [] if expected == actual else [f"{path}: {expected!r} != {actual!r}"]


def run_corpus(runs, *, backend="python", path_backend="python", stem_backend="python", events_backend="python", projection_backend="python", crossings_backend="python", structure_backend="python", dam_backend="python", passages_backend="python", polygons_backend="python", waterbodies_backend="python", sources_backend="python", connections_backend="python", donor_backend="python", context_backend="python", side_paths_backend="python", topology_backend="python", groups_backend="python", side_metadata_backend="python", side_routes_backend="python", underground_backend="python", underground_flags_backend="python", transfers_backend="python", direct_branches_backend="python", side_features_backend="python", canal_backend="python", finalize_backend="python", rust_command=None):
    cases, timings = {}, {}
    for name, filename, river_id, old_canal in CASES:
        dataset = load_case(filename, old_canal)
        if name == "equal_paths":
            # Preserve the symmetric main-path diamond, omit invalid segments
            # from this separate full-model case. edge_cases keeps them all.
            del dataset.ways[13]
        request = {"schema_version": 1, "river_id": river_id,
                   "dataset": dataset.to_overpass_json()}
        durations, first = [], None
        for _ in range(runs):
            started = time.perf_counter()
            output = snapshot(dataset, river_id, backend=backend, path_backend=path_backend, stem_backend=stem_backend, events_backend=events_backend, projection_backend=projection_backend, crossings_backend=crossings_backend, structure_backend=structure_backend, dam_backend=dam_backend, passages_backend=passages_backend, polygons_backend=polygons_backend, waterbodies_backend=waterbodies_backend, sources_backend=sources_backend, connections_backend=connections_backend, donor_backend=donor_backend, context_backend=context_backend, side_paths_backend=side_paths_backend, topology_backend=topology_backend, groups_backend=groups_backend, side_metadata_backend=side_metadata_backend, side_routes_backend=side_routes_backend, underground_backend=underground_backend, underground_flags_backend=underground_flags_backend, transfers_backend=transfers_backend, direct_branches_backend=direct_branches_backend, side_features_backend=side_features_backend, canal_backend=canal_backend, finalize_backend=finalize_backend, rust_command=rust_command)
            durations.append(time.perf_counter()-started)
            if first is None:
                first = output
            elif differences(first, output):
                raise ValueError(f"{name}: repeated Python results differ")
        cases[name] = {"fixture": filename, "river_id": river_id,
                       "input_sha256": hashlib.sha256(canonical_bytes(request)).hexdigest(),
                       "output": first}
        timings[name] = {"seconds": durations, "median_seconds": statistics.median(durations)}
    return {"schema_version": 1, "cases": cases}, timings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", type=Path, help="Compare with an existing reference; never modify it")
    action.add_argument("--record", type=Path, help="Explicitly write/replace a reviewed Python reference")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--path-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--stem-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--events-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--direct-branches-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--side-features-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--canal-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--finalize-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--transfers-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--underground-flags-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--underground-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--side-routes-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--side-metadata-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--groups-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--topology-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--side-paths-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--context-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--donor-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--connections-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--sources-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--waterbodies-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--polygons-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--passages-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--dam-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--structure-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--crossings-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--projection-backend", choices=("python", "rust", "compare"), default="python")
    parser.add_argument("--rust-command", help="Built native worker; required for rust/compare")
    parser.add_argument("--report", type=Path, help="Optional local timings/environment JSON")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be positive")
    if (args.backend != "python" or args.path_backend != "python" or args.stem_backend != "python" or args.events_backend != "python" or args.projection_backend != "python" or args.crossings_backend != "python" or args.structure_backend != "python" or args.dam_backend != "python" or args.passages_backend != "python" or args.polygons_backend != "python" or args.waterbodies_backend != "python" or args.sources_backend != "python" or args.connections_backend != "python" or args.donor_backend != "python" or args.context_backend != "python" or args.side_paths_backend != "python" or args.topology_backend != "python" or args.groups_backend != "python" or args.side_metadata_backend != "python" or args.side_routes_backend != "python" or args.underground_backend != "python" or args.underground_flags_backend != "python" or args.transfers_backend != "python" or args.finalize_backend != "python" or args.canal_backend != "python" or args.side_features_backend != "python" or args.direct_branches_backend != "python") and not args.rust_command:
        parser.error("rust/compare backends require --rust-command")
    if args.record and (args.backend != "python" or args.path_backend != "python" or args.stem_backend != "python" or args.events_backend != "python" or args.projection_backend != "python" or args.crossings_backend != "python" or args.structure_backend != "python" or args.dam_backend != "python" or args.passages_backend != "python" or args.polygons_backend != "python" or args.waterbodies_backend != "python" or args.sources_backend != "python" or args.connections_backend != "python" or args.donor_backend != "python" or args.context_backend != "python" or args.side_paths_backend != "python" or args.topology_backend != "python" or args.groups_backend != "python" or args.side_metadata_backend != "python" or args.side_routes_backend != "python" or args.underground_backend != "python" or args.underground_flags_backend != "python" or args.transfers_backend != "python" or args.finalize_backend != "python" or args.canal_backend != "python" or args.side_features_backend != "python" or args.direct_branches_backend != "python"):
        parser.error("references may only be recorded from Python")
    if args.report and args.report.resolve() == (args.check or args.record).resolve():
        parser.error("reference and report must have different paths")
    reference, timings = run_corpus(args.runs, backend=args.backend,
        path_backend=args.path_backend, stem_backend=args.stem_backend, events_backend=args.events_backend, projection_backend=args.projection_backend, crossings_backend=args.crossings_backend, structure_backend=args.structure_backend, dam_backend=args.dam_backend, passages_backend=args.passages_backend, polygons_backend=args.polygons_backend, waterbodies_backend=args.waterbodies_backend, sources_backend=args.sources_backend, connections_backend=args.connections_backend, donor_backend=args.donor_backend, context_backend=args.context_backend, side_paths_backend=args.side_paths_backend, topology_backend=args.topology_backend, groups_backend=args.groups_backend, side_metadata_backend=args.side_metadata_backend, side_routes_backend=args.side_routes_backend, underground_backend=args.underground_backend, underground_flags_backend=args.underground_flags_backend, transfers_backend=args.transfers_backend, direct_branches_backend=args.direct_branches_backend, side_features_backend=args.side_features_backend, canal_backend=args.canal_backend, finalize_backend=args.finalize_backend, rust_command=args.rust_command)
    mismatches = []
    if args.check:
        mismatches = differences(json.loads(args.check.read_text()), reference)
    else:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(json.dumps(reference, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({"backend": args.backend, "path_backend": args.path_backend, "stem_backend": args.stem_backend, "events_backend": args.events_backend, "projection_backend": args.projection_backend, "crossings_backend": args.crossings_backend, "structure_backend": args.structure_backend, "dam_backend": args.dam_backend, "passages_backend": args.passages_backend, "polygons_backend": args.polygons_backend, "waterbodies_backend": args.waterbodies_backend, "sources_backend": args.sources_backend, "connections_backend": args.connections_backend, "donor_backend": args.donor_backend, "context_backend": args.context_backend, "side_paths_backend": args.side_paths_backend, "topology_backend": args.topology_backend, "groups_backend": args.groups_backend, "side_metadata_backend": args.side_metadata_backend, "side_routes_backend": args.side_routes_backend, "underground_backend": args.underground_backend, "underground_flags_backend": args.underground_flags_backend, "transfers_backend": args.transfers_backend, "finalize_backend": args.finalize_backend, "canal_backend": args.canal_backend, "side_features_backend": args.side_features_backend, "direct_branches_backend": args.direct_branches_backend, "platform": platform.platform(),
            "python": platform.python_version(), "versions": {name: version(name) for name in
            ("networkx", "pyproj", "shapely")}, "runs": args.runs,
            "timings": timings, "differences": mismatches}, indent=2)+"\n")
    for mismatch in mismatches[:20]:
        print(mismatch)
    print(f"{len(reference['cases'])} cases, {len(mismatches)} differences; graph: {args.backend}; main path: {args.path_backend}; stem: {args.stem_backend}; events: {args.events_backend}; projection: {args.projection_backend}; crossings: {args.crossings_backend}; structures: {args.structure_backend}; dams: {args.dam_backend}; passage nodes: {args.passages_backend}; polygons: {args.polygons_backend}; terminal waterbodies: {args.waterbodies_backend}; sources: {args.sources_backend}; connections: {args.connections_backend}; transfer donor: {args.donor_backend}; terminal context: {args.context_backend}; side paths: {args.side_paths_backend}; branch topology: {args.topology_backend}; side groups: {args.groups_backend}; side metadata: {args.side_metadata_backend}; side routes: {args.side_routes_backend}; underground runs: {args.underground_backend}; underground flags: {args.underground_flags_backend}; transfers: {args.transfers_backend}; finalize: {args.finalize_backend}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
