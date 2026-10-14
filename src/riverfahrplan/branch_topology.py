"""Native branch primitives; metadata and branch assembly stay in Python."""
from .graph_rust import _run


def select(mode, node_ids, main_nodes, *, main_index=None, distances=None, dataset=None,
           path=(), junction=None, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown branch topology backend: {backend}")
    if backend == "python":
        return reference()
    request = {"schema_version": 26, "mode": mode, "node_ids": list(node_ids), "main_nodes": sorted(main_nodes),
               "main_index": [{"node": n, "index": i} for n, i in (main_index or {}).items()],
               "distances": [{"node": n, "distance_m": d} for n, d in (distances or {}).items()],
               "nodes": [] if dataset is None else [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
               "path": list(path), "junction": junction}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "result"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid branch topology schema")
        result = value["result"]
        if mode == "side":
            if result is not None and (type(result) is not str or result not in {"left", "right"}):
                raise ValueError("invalid branch side")
            return result
        hits = list(dict.fromkeys(n for n in node_ids if n in main_nodes))
        if mode == "classify":
            if result is None:
                return None
            if (type(result) is not list or len(result) != 3 or type(result[0]) is not str
                    or result[0] not in {"tributary", "distributary", "side_stream"}
                    or type(result[1]) is not int or result[1] not in hits
                    or (result[2] is not None and type(result[2]) is not int)
                    or (result[0] == "side_stream" and (len(hits) < 2 or result[2] not in hits or result[1] == result[2]))
                    or (result[0] != "side_stream" and (len(hits) != 1 or result[2] is not None))):
                raise ValueError("invalid branch classification evidence")
            return tuple(result)
        if mode == "connections":
            if type(result) is not list or len(result) != (2 if len(hits) >= 2 else 0):
                raise ValueError("invalid directed branch connections")
            roles = set()
            for c in result:
                if (type(c) is not dict or set(c) != {"node_id", "km", "role"}
                        or type(c["node_id"]) is not int or c["role"] not in {"outlet", "inlet"}
                        or type(c["km"]) not in (int, float) or c["role"] in roles
                        or c["node_id"] != (hits[0] if c["role"] == "outlet" else hits[-1])
                        or c["km"] != distances[c["node_id"]] / 1000):
                    raise ValueError("invalid branch connection evidence")
                roles.add(c["role"])
            if result != sorted(result, key=lambda c: (c["km"], c["role"])):
                raise ValueError("invalid branch connection order")
            return [{key: c[key] for key in ("node_id", "km", "role")} for c in result]
        raise ValueError("invalid branch topology mode")

    actual = _run(rust_command, "--branch-topology", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError(f"Rust/Python branch topology mismatch: {mode}")
        return expected
    return actual
