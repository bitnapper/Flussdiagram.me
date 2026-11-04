"""Strict native geodesy and tunnel flags, with NetworkX view-order adaptation."""
from functools import lru_cache
import math
from pathlib import Path
from .graph_rust import _run
from .catalogue_rust import unicode_name_contract


@lru_cache(maxsize=1)
def proj_runtime():
    import pyproj
    root=Path(pyproj.__file__).parent.parent
    candidates=[]
    for directory in (root/"pyproj.libs",Path(pyproj.__file__).parent/".dylibs"):
        if directory.is_dir():candidates.extend(p for p in directory.iterdir() if p.is_file() and p.name.startswith("libproj") and (".so" in p.name or p.name.endswith(".dylib")))
    if len(candidates)!=1:raise ValueError("a unique bundled PyProj PROJ runtime is required")
    return str(candidates[0].resolve()),pyproj.proj_version_str


def select_flag(dataset,way,relation,kind,minimum_km,*,backend,rust_command,reference):
    if backend not in {"python","rust","compare"}:raise ValueError(f"unknown underground flags backend: {backend}")
    if backend=="python":return reference()
    import networkx as nx
    from .graph import GEOD
    library,version=proj_runtime();_,spaces=unicode_name_contract()
    mode="compensated" if sum([1e16,1.,1.])==1e16+2. else "plain"
    def member(m):
        valid=True;ref=None
        if m.get("type")=="way" and (m.get("role") or "") not in {"side_stream","anabranch","tributary"}:
            try:ref=int(m["ref"]);valid=-(2**63)<=ref<2**63
            except (KeyError,TypeError,ValueError,OverflowError):valid=False
        return {"object_type":m.get("type"),"role":m.get("role"),"reference":ref if valid else None,"valid":valid}
    request={"schema_version":31,"mode":"prepare","kind":kind,"way_id":None if way is None else way.osm_id,
             "relation_id":None if relation is None else relation.osm_id,
             "nodes":[{"id":n.osm_id,"lon":n.lon,"lat":n.lat} for n in dataset.nodes.values()],
             "ways":[{"id":w.osm_id,"nodes":w.node_ids,"tags":w.tags} for w in dataset.ways.values()],
             "relations":[{"id":r.osm_id,"members":[member(m) for m in r.members]} for r in dataset.relations.values()],
             "minimum_km":minimum_km,"whitespace":spaces,"sum_mode":mode,
             "proj_library":library,"proj_version":version,"a":GEOD.a,"f":GEOD.f}

    def decode_prepare(v):
        if (type(v) is not dict or set(v)!={"schema_version","way_flag","edges"} or type(v["schema_version"]) is not int or v["schema_version"]!=1
                or type(v["way_flag"]) is not bool or type(v["edges"]) is not list or (v["way_flag"] and (kind=="relation" or v["edges"]))
                or (v["edges"] and (kind=="way" or relation is None))):
            raise ValueError("invalid underground flag graph schema")
        graph=nx.Graph()
        for e in v["edges"]:
            if (type(e) is not dict or set(e)!={"nodes","length_m"} or type(e["nodes"]) is not list or len(e["nodes"])!=2
                    or any(type(n) is not int or n not in dataset.nodes for n in e["nodes"]) or e["nodes"][0]==e["nodes"][1]
                    or graph.has_edge(*e["nodes"]) or type(e["length_m"]) not in (int,float) or not math.isfinite(e["length_m"]) or e["length_m"]<0):
                raise ValueError("invalid underground geodesic edge")
            graph.add_edge(*e["nodes"],length_m=e["length_m"])
        return v["way_flag"],graph
    way_flag,graph=_run(rust_command,"--underground-flags",request,300,decoder=decode_prepare)
    actual=way_flag
    if not actual and graph:
        edges=[{"nodes":[a,b],"length_m":d["length_m"]} for a,b,d in graph.edges(data=True)]
        def components(v):
            if type(v) is not dict or set(v)!={"schema_version","components"} or type(v["schema_version"]) is not int or v["schema_version"]!=1 or type(v["components"]) is not list:
                raise ValueError("invalid underground component schema")
            seen={};views=[]
            for i,ns in enumerate(v["components"]):
                if type(ns) is not list or not ns or any(type(n) is not int or n not in graph or n in seen for n in ns) or len(set(ns))!=len(ns):raise ValueError("invalid underground component partition")
                members=set()
                for n in ns:members.add(n);seen[n]=i
                views.append(graph.subgraph(members))
            if set(seen)!=set(graph) or any(seen[a]!=seen[b] for a,b in graph.edges):raise ValueError("incomplete underground components")
            return views
        views=_run(rust_command,"--main-components",{"schema_version":8,"edges":edges},300,decoder=components)
        classify={"schema_version":31,"mode":"classify","component_lengths":[[d["length_m"] for _,_,d in v.edges(data=True)] for v in views],"minimum_km":minimum_km,"sum_mode":mode}
        def decode_flag(v):
            if type(v) is not dict or set(v)!={"schema_version","flag"} or type(v["schema_version"]) is not int or v["schema_version"]!=1 or type(v["flag"]) is not bool:raise ValueError("invalid underground flag response")
            return v["flag"]
        actual=_run(rust_command,"--underground-flags",classify,300,decoder=decode_flag)
    if backend=="compare":
        expected=reference()
        if actual!=expected:raise ValueError("Rust/Python underground flags mismatch")
        return expected
    return actual
