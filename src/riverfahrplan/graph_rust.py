"""Explicit graph migration boundary; Python remains the default backend."""
import json
import math
import os
from pathlib import Path
import signal
import subprocess

from .native_contracts import WGS84_A, WGS84_F


def _run(command, mode, request, timeout, *, decoder=None):
    if not command or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Rust-Graph benötigt Binary und positiven endlichen Timeout")
    from .worker_session import RustWorkerSession
    if isinstance(command, RustWorkerSession):
        return command.run(mode, request, timeout, decoder=decoder or _decode)
    argv = [os.fspath(command)] if isinstance(command, (str, os.PathLike)) else list(command)
    process = None
    try:
        process = subprocess.Popen([*argv, mode], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=os.name == "posix")
        output, errors = process.communicate(
            json.dumps(request, ensure_ascii=False, allow_nan=False), timeout=timeout)
    except BaseException as error:
        if process is not None:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.communicate()
        if isinstance(error, (OSError, subprocess.TimeoutExpired)):
            raise ValueError(f"Rust-Graph fehlgeschlagen: {error}") from error
        raise
    if process.returncode:
        raise ValueError(f"Rust-Graph fehlgeschlagen (Exit {process.returncode}): {errors[:1000]}")
    try:
        return (decoder or _decode)(json.loads(output))
    except (ValueError, TypeError, KeyError) as error:
        raise ValueError(f"Rust-Graph liefert ungültiges Ergebnis: {error}") from error


def _restore_main_way_ids(main_ids, parts):
    """Validate and preserve the original Python set construction history."""
    def ids(items):
        if type(items) is not list or any(type(n) is not int for n in items) or len(set(items)) != len(items):
            raise ValueError("invalid integer IDs")
        return items
    main_ids = ids(main_ids)
    if parts is None:
        main_set = set(main_ids)
    else:
        if type(parts) is not dict or set(parts) != {"direct", "included", "excluded"} or any(type(v) is not list for v in parts.values()):
            raise ValueError("invalid main way set history")
        main_set = (set(ids(parts["direct"])) - set(ids(parts["excluded"]))) | set(ids(parts["included"]))
        if main_set != set(main_ids):
            raise ValueError("inconsistent main way IDs")
    return main_set


def _decode(value):
    import networkx as nx

    from .graph import GraphResult
    keys = {"schema_version", "node_order", "edges", "directed_votes",
            "main_way_ids", "main_edge_keys", "main_edge_order", "main_way_parts"}
    if (type(value) is not dict or set(value) != keys
            or type(value["schema_version"]) is not int or value["schema_version"] != 1
            or any(type(value[k]) is not list for k in keys - {"schema_version", "main_way_parts"})):
        raise ValueError("invalid graph schema")

    def ids(items):
        if any(type(n) is not int for n in items) or len(set(items)) != len(items):
            raise ValueError("invalid integer IDs")
        return items

    def pair(items):
        if type(items) is not list or len(items) != 2:
            raise ValueError("invalid edge endpoints")
        return tuple(ids(items))

    ids(value["node_order"])
    main_ids = ids(value["main_way_ids"])
    main_set = _restore_main_way_ids(main_ids, value["main_way_parts"])
    graph, directed = nx.Graph(), nx.DiGraph()
    for e in value["edges"]:
        if type(e) is not dict or set(e) != {"nodes", "length_m", "way_ids", "is_main"}:
            raise ValueError("invalid edge record")
        a, b = pair(e["nodes"])
        if (graph.has_edge(a, b) or type(e["is_main"]) is not bool
                or type(e["length_m"]) not in (int, float)
                or not math.isfinite(e["length_m"]) or e["length_m"] < 0
                or type(e["way_ids"]) is not list or not e["way_ids"]):
            raise ValueError("invalid edge attributes")
        ways = set(ids(e["way_ids"]))
        if e["is_main"] != bool(ways.intersection(main_ids)):
            raise ValueError("invalid main edge flag")
        graph.add_edge(a, b, length_m=float(e["length_m"]), way_ids=ways, is_main=e["is_main"])
    if list(graph.nodes) != value["node_order"]:
        raise ValueError("invalid node insertion order")
    for vote in value["directed_votes"]:
        if type(vote) is not dict or set(vote) != {"nodes", "votes"}:
            raise ValueError("invalid direction record")
        a, b = pair(vote["nodes"])
        if (not graph.has_edge(a, b) or directed.has_edge(a, b)
                or type(vote["votes"]) is not int or vote["votes"] < 1):
            raise ValueError("invalid direction votes")
        directed.add_edge(a, b, votes=vote["votes"])
    if any(not (directed.has_edge(a, b) or directed.has_edge(b, a)) for a, b in graph.edges):
        raise ValueError("missing direction votes")
    main_keys = [pair(p) for p in value["main_edge_keys"]]
    main_order = [pair(p) for p in value["main_edge_order"]]
    if (main_keys != sorted(set(main_keys)) or len(set(main_order)) != len(main_order)
            or set(main_order) != set(main_keys)
            or set(main_keys) != {tuple(sorted((a, b))) for a, b, d in graph.edges(data=True) if d["is_main"]}):
        raise ValueError("invalid main edge IDs")
    # Preserve the Python set's insertion history as well as graph adjacency.
    return GraphResult(graph, directed, main_set, set(main_order))


def geodesic_runtime_contract():
    from .underground_flags import proj_runtime
    library,version=proj_runtime()
    # This graph boundary has always specified WGS84 independently of Python
    # inverse calls; pass the identical public ellipsoid constants as config.
    return {"library":library,"version":version,"a":WGS84_A,"f":WGS84_F}


def build_graph_rust(dataset, river_id, *, command, timeout=300):
    """Small-input/reference adapter, not a full-build JSON dataset handoff."""
    request = {"schema_version": 32, "river_id": river_id, "geodesic_runtime":geodesic_runtime_contract(),
        "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
        "ways": [{"id": w.osm_id, "nodes": w.node_ids, "tags": w.tags,
                  "name_key": (w.tags.get("name") or "").strip().casefold()} for w in dataset.ways.values()],
        "relations": [{"id": r.osm_id, "tags": r.tags, "members": r.members} for r in dataset.relations.values()]}
    return _run(command, "--graph", request, timeout)


def read_pbf_graph_rust(paths, river_id, *, command, osmium_command="osmium", filters=None, timeout=1800):
    """Import PBF and construct graph in the same Rust process/dataset."""
    from .catalogue_rust import unicode_name_contract
    from .pbf import REGIONAL_FILTER_EXPRESSIONS
    if os.name != "posix":
        raise ValueError("Rust-PBF-Graph benötigt POSIX-Prozessgruppen")
    folds, spaces = unicode_name_contract()
    request = {"schema_version": 33, "river_id": river_id, "geodesic_runtime":geodesic_runtime_contract(),
        "paths": [str(Path(p).resolve(strict=True)) for p in paths],
        "osmium_command": str(osmium_command),
        "filters": list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters),
        "casefold": folds, "whitespace": spaces}
    return _run(command, "--pbf-graph", request, timeout)


def assert_graph_equivalent(expected, actual):
    """Check topology, attributes and all graph iteration orders."""
    if expected.main_way_ids != actual.main_way_ids or expected.main_edge_keys != actual.main_edge_keys:
        raise ValueError("Rust/Python graph mismatch: main IDs")
    if list(expected.main_way_ids) != list(actual.main_way_ids):
        raise ValueError("Rust/Python graph mismatch: main way set iteration")
    if list(expected.main_edge_keys) != list(actual.main_edge_keys):
        raise ValueError("Rust/Python graph mismatch: main edge set iteration")
    for label, a, b in [("graph", expected.graph, actual.graph), ("directions", expected.directed_votes, actual.directed_votes)]:
        if list(a.nodes) != list(b.nodes):
            raise ValueError(f"Rust/Python graph mismatch: {label} node order")
        for node in a.nodes:
            if list(a[node]) != list(b[node]):
                raise ValueError(f"Rust/Python graph mismatch: {label} adjacency at {node}")
            if a.is_directed() and list(a.predecessors(node)) != list(b.predecessors(node)):
                raise ValueError(f"Rust/Python graph mismatch: predecessor order at {node}")
        for u, v, data in a.edges(data=True):
            other = b[u][v]
            if data.keys() != other.keys() or any(
                value != other[key]
                for key, value in data.items()
            ):
                raise ValueError(f"Rust/Python graph mismatch: {label} edge {u}/{v}")
