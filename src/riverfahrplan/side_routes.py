"""Native route assembly with original representative and side-path objects."""
import math
from .graph_rust import _run


def assemble_routes(graph, paths, alternatives, main_index, distances, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown side routes backend: {backend}")
    if backend == "python":
        return reference()
    request = {"schema_version": 29, "paths": [{k:c[k] for k in ("nodes", "outlet", "inlet", "length_m")} for c in paths],
               "alternatives": [c["nodes"] for c in alternatives],
               "edges": [{"a":a, "b":b, "length_m":d["length_m"], "way_ids":sorted(d["way_ids"])} for a,b,d in graph.edges(data=True)],
               "main_index": [{"node":n, "index":i} for n,i in main_index.items()],
               "distances": [{"node":n, "distance_m":d} for n,d in distances.items()],
               "outlet_order": list({c["outlet"] for c in paths}), "inlet_order": list({c["inlet"] for c in paths})}

    def decode(v):
        keys = {"schema_version", "connections", "junction", "rejoin", "representative_index", "side_path_index", "side_paths"}
        if (type(v) is not dict or set(v) != keys or type(v["schema_version"]) is not int or v["schema_version"] != 1
                or any(type(v[k]) is not int for k in ("junction", "rejoin", "representative_index", "side_path_index"))
                or type(v["connections"]) is not list or not v["connections"] or type(v["side_paths"]) is not list):
            raise ValueError("invalid side routes schema")
        connections = []
        for role in ("outlet", "inlet"):
            for node in sorted(request[role + "_order"], key=main_index.get):
                connections.append({"node_id":node, "km":distances[node]/1000, "role":role})
        connections.sort(key=lambda c:(c["km"],c["role"]))
        if (any(type(c) is not dict or set(c) != {"node_id", "km", "role"} or type(c["node_id"]) is not int
                or type(c["km"]) not in (int,float) or type(c["role"]) is not str for c in v["connections"])
                or v["connections"] != connections or v["junction"] != connections[0]["node_id"] or v["rejoin"] != connections[-1]["node_id"]):
            raise ValueError("invalid side port evidence or order")
        i, j = v["representative_index"], v["side_path_index"]
        if i < 0 or i >= len(paths) or i != max(range(len(paths)),key=lambda n:paths[n]["length_m"]):
            raise ValueError("invalid side representative selection")
        side = next((n for n,c in enumerate(paths) if v["junction"] in c["nodes"]), i)
        if j != side:
            raise ValueError("invalid side geometry path selection")
        route = paths[i]["nodes"]
        walked = {route[0]:0.}
        for a,b in zip(route,route[1:]):walked[b] = walked[a] + graph[a][b]["length_m"]
        seen = set()
        section_keys = {"node_ids", "way_ids", "start_node_id", "end_node_id", "start_distance_km", "end_distance_km"}
        for c in v["side_paths"]:
            if (type(c) is not dict or set(c) != section_keys or any(type(c[k]) is not int for k in ("start_node_id", "end_node_id"))
                    or type(c["node_ids"]) is not list or type(c["way_ids"]) is not list
                    or any(type(n) is not int for n in c["node_ids"] + c["way_ids"])
                    or any(type(c[k]) not in (int,float) or not math.isfinite(c[k]) for k in ("start_distance_km", "end_distance_km"))):
                raise ValueError("invalid alternate section fields")
            start,end = c["start_node_id"],c["end_node_id"]
            if start not in walked or end not in walked or walked[start] >= walked[end]:
                raise ValueError("invalid alternate section interval")
            nodes = c["node_ids"]
            if any(not graph.has_edge(a,b) for a,b in zip(nodes,nodes[1:])):
                raise ValueError("unknown alternate section edge")
            ids = sorted(set().union(*(graph[a][b]["way_ids"] for a,b in zip(nodes,nodes[1:]))))
            if (c["way_ids"] != ids or c["start_distance_km"] != walked[start]/1000 or c["end_distance_km"] != walked[end]/1000
                    or not any(start in a["nodes"] and end in a["nodes"]
                               and nodes == a["nodes"][a["nodes"].index(start):a["nodes"].index(end)+1] for a in alternatives)):
                raise ValueError("invalid alternate section route evidence")
            identity = (start,end,tuple(ids))
            if identity in seen:
                raise ValueError("duplicate alternate section")
            seen.add(identity)
        return {"connections":connections, "junction":v["junction"], "rejoin":v["rejoin"],
                "representative_path":paths[i], "side_path":paths[j]["nodes"],
                "side_paths":[{key: c[key] for key in ("node_ids", "way_ids", "start_node_id", "end_node_id", "start_distance_km", "end_distance_km")}
                              for c in v["side_paths"]]}

    actual = _run(rust_command, "--side-routes", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if (actual != expected or actual["representative_path"] is not expected["representative_path"]
                or actual["side_path"] is not expected["side_path"]):
            raise ValueError("Rust/Python side routes mismatch")
        return expected
    return actual
