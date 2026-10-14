"""Explicit native directed side graph/search, preserving adjacency order."""
import math
import networkx as nx
from .graph_rust import _run


def _backend(backend):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown side paths backend: {backend}")


def _request(mode):
    return {"schema_version": 25, "mode": mode, "sum_mode": "compensated" if sum([1e16, 1., 1.]) == 1e16 + 2. else "plain", "main_way_ids": [], "excluded_way_ids": [],
            "ways": [], "edges": [], "node_order": [], "adjacency": [], "main_nodes": []}


def _ids(value):
    if type(value) is not list or any(type(n) is not int for n in value) or len(set(value)) != len(value):
        raise ValueError("invalid side IDs")
    return value


def _number(v):
    return type(v) in (int, float) and math.isfinite(v) and v >= 0


def _schema(v, keys):
    if type(v) is not dict or set(v) != keys | {"schema_version"} or type(v["schema_version"]) is not int or v["schema_version"] != 1:
        raise ValueError("invalid side paths schema")


def graph(dataset, result, excluded_way_ids, *, backend, rust_command, reference):
    _backend(backend)
    if backend == "python":
        return reference()
    from .graph import is_flowing_waterway
    request = _request("graph")
    excluded_way_ids = set(excluded_way_ids)
    request.update(main_way_ids=sorted(result.main_way_ids), excluded_way_ids=sorted(excluded_way_ids),
                   ways=[{"id": w.osm_id, "nodes": w.node_ids, "waterway": w.tags.get("waterway")} for w in dataset.ways.values()],
                   edges=[{"a": a, "b": b, "length_m": d["length_m"], "way_ids": sorted(d["way_ids"])} for a, b, d in result.graph.edges(data=True)])

    def decode(value):
        _schema(value, {"node_order", "edge_order"})
        order = _ids(value["node_order"])
        if type(value["edge_order"]) is not list:
            raise ValueError("invalid side edge order")
        actual = nx.DiGraph()
        for e in value["edge_order"]:
            if (type(e) is not dict or set(e) != {"a", "b", "length_m", "way_ids"}
                    or type(e["a"]) is not int or type(e["b"]) is not int
                    or actual.has_edge(e["a"], e["b"]) or not _number(e["length_m"])
                    or not result.graph.has_edge(e["a"], e["b"])):
                raise ValueError("invalid directed side edge")
            ways = _ids(e["way_ids"])
            if not ways or ways != sorted(ways) or e["length_m"] != result.graph[e["a"]][e["b"]]["length_m"]:
                raise ValueError("invalid side edge length or ways")
            for wid in ways:
                w = dataset.ways.get(wid)
                if (w is None or wid in result.main_way_ids or wid in excluded_way_ids
                        or not is_flowing_waterway(w.tags) or (e["a"], e["b"]) not in zip(w.node_ids, w.node_ids[1:])):
                    raise ValueError("invalid side edge Way evidence")
            actual.add_edge(e["a"], e["b"], length_m=e["length_m"], way_ids=set(ways))
        if list(actual) != order:
            raise ValueError("invalid side node order")
        return actual

    actual = _run(rust_command, "--side-paths", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        assert_graph(expected, actual)
        return expected
    return actual


def assert_graph(expected, actual):
    if list(expected) != list(actual):
        raise ValueError("Rust/Python side graph node order mismatch")
    for n in expected:
        if list(expected[n]) != list(actual[n]) or list(expected.predecessors(n)) != list(actual.predecessors(n)):
            raise ValueError("Rust/Python side graph adjacency order mismatch")
        if any(expected[n][b] != actual[n][b] for b in expected[n]):
            raise ValueError("Rust/Python side graph attributes mismatch")


def paths(g, main_nodes, *, backend, rust_command, reference):
    _backend(backend)
    if backend == "python":
        return reference()
    request = _request("paths")
    request.update(node_order=list(g), main_nodes=sorted(main_nodes),
                   edges=[{"a": a, "b": b, "length_m": d["length_m"], "way_ids": sorted(d["way_ids"])} for a, b, d in g.edges(data=True)],
                   adjacency=[{"node": n, "successors": list(g[n]), "predecessors": list(g.predecessors(n))} for n in g])

    def decode(value):
        _schema(value, {"candidates", "diagnostics"})
        if type(value["candidates"]) is not list or type(value["diagnostics"]) is not list:
            raise ValueError("invalid side path plans")

        def candidate(c, alternate=False):
            keys = {"nodes", "outlet", "inlet", "length_m"}
            if type(c) is not dict or set(c) not in [keys, keys | {"alternatives"}] or (alternate and set(c) != keys):
                raise ValueError("invalid side candidate fields")
            ns = c["nodes"]
            if (type(ns) is not list or len(ns) < 2 or any(type(n) is not int for n in ns)
                    or type(c["outlet"]) is not int or type(c["inlet"]) is not int
                    or c["outlet"] != ns[0] or c["inlet"] != ns[-1]
                    or ns[0] not in main_nodes or ns[-1] not in main_nodes
                    or any(n in main_nodes for n in ns[1:-1])
                    or len(set(ns[1:-1])) != len(ns[1:-1])
                    or any(not g.has_edge(a, b) for a, b in zip(ns, ns[1:]))
                    or not _number(c["length_m"])
                    or c["length_m"] != sum(g[a][b]["length_m"] for a, b in zip(ns, ns[1:]))):
                raise ValueError("invalid directed side path evidence")
            if "alternatives" in c:
                if type(c["alternatives"]) is not list or len(c["alternatives"]) > 16:
                    raise ValueError("invalid alternative limit")
                seen = {tuple(ns)}
                for a in c["alternatives"]:
                    candidate(a, True)
                    if (a["outlet"], a["inlet"]) != (c["outlet"], c["inlet"]) or tuple(a["nodes"]) in seen:
                        raise ValueError("invalid alternate ports or duplicate")
                    seen.add(tuple(a["nodes"]))
        ports = set()
        for c in value["candidates"]:
            candidate(c)
            port = (c["outlet"], c["inlet"])
            if port in ports:
                raise ValueError("duplicate side ports")
            ports.add(port)
        for d in value["diagnostics"]:
            if type(d) is not dict or d.get("reason") not in {"too_large", "cycle", "path_limit"}:
                raise ValueError("invalid side diagnostic")
            reason = d["reason"]
            keys = {"outlet_node_id", "inlet_node_id", "node_count", "node_ids", "way_ids", "reason"}
            if reason != "cycle":
                keys.add("limit")
            if (set(d) != keys or type(d["outlet_node_id"]) is not int or type(d["inlet_node_id"]) is not int
                    or (d["outlet_node_id"], d["inlet_node_id"]) not in ports
                    or type(d["node_count"]) is not int or d["node_count"] < 0
                    or (reason != "cycle" and (type(d["limit"]) is not int or d["limit"] != (80 if reason == "too_large" else 16)))):
                raise ValueError("invalid side diagnostic fields")
            ns, ws = _ids(d["node_ids"]), _ids(d["way_ids"])
            if ns != sorted(ns) or ws != sorted(ws) or d["node_count"] != len(set(ns) - {d["outlet_node_id"], d["inlet_node_id"]}):
                raise ValueError("invalid side diagnostic evidence")
            if any(n not in g for n in ns) or set(ws) != set().union(*(g[a][b]["way_ids"] for a, b in g.subgraph(ns).edges)):
                raise ValueError("invalid side diagnostic graph evidence")
        diagnostics = [{key: d[key] for key in ("outlet_node_id", "inlet_node_id", "node_count", "node_ids", "way_ids", "reason", "limit") if key in d}
                       for d in value["diagnostics"]]
        return value["candidates"], diagnostics

    actual = _run(rust_command, "--side-paths", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python directed side paths mismatch")
        return expected
    return actual
