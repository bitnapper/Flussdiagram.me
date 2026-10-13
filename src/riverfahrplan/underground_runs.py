"""Native mapped main/side underground runs; geodetic tributary flags separate."""
import math
from .graph_rust import _run
from .catalogue_rust import unicode_name_contract


def select_runs(dataset, result, path, distances, branch, minimum_km, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown underground runs backend: {backend}")
    if backend == "python":
        return reference()
    _, spaces = unicode_name_contract()
    def connection(c):
        node = c.get("node_id")
        if type(node) is int and not -(2**63) <= node < 2**63:node = str(node)
        return {"node_id":node, "role":c.get("role"), "km":c.get("km")}
    request = {"schema_version":30, "mode":"main" if branch is None else "side", "path":path,
               "selected_way_ids":sorted(result.main_way_ids if branch is None else set(branch.way_ids)),
               "ways":[{"id":w.osm_id,"tags":w.tags} for w in dataset.ways.values()],
               "edges":[{"a":a,"b":b,"length_m":e["length_m"],"way_ids":sorted(e["way_ids"])} for a,b,e in result.graph.edges(data=True)],
               "distances":[{"node":n,"distance_m":d} for n,d in distances.items()],
               "path_length_km":None if branch is None else branch.path_length_km,
               "connections":[] if branch is None else [connection(c) for c in branch.connections],
               "minimum_km":minimum_km, "whitespace":spaces}

    def decode(v):
        if (type(v) is not dict or set(v)!={"schema_version","sections","full"}
                or type(v["schema_version"]) is not int or v["schema_version"]!=1
                or type(v["sections"]) is not list or type(v["full"]) is not bool
                or (branch is None and v["full"])):
            raise ValueError("invalid underground runs schema")
        for section in v["sections"]:
            if (type(section) is not list or len(section)!=2
                    or any(type(x) not in (int,float) or not math.isfinite(x) for x in section)):
                raise ValueError("invalid underground section")
        if v["full"] and len(v["sections"])!=1:
            raise ValueError("invalid full underground flag")
        return v["sections"] if branch is None else (v["sections"],v["full"])

    actual = _run(rust_command,"--underground-runs",request,300,decoder=decode)
    if backend=="compare":
        expected=reference()
        if actual!=expected:raise ValueError("Rust/Python underground runs mismatch")
        return expected
    return actual
