"""Native transfers with explicit Python set/view iteration configuration."""
from dataclasses import asdict,fields,MISSING
import math
import networkx as nx
from .graph_rust import _run,geodesic_runtime_contract
from .model import RiverBranch


def detect_transfers(dataset,result,path,distances,river_name,*,backend,rust_command,reference):
    if backend not in {"python","rust","compare"}:raise ValueError(f"unknown transfers backend: {backend}")
    if backend=="python":return reference()
    def member(m):
        ref=None;valid=True
        if m.get("type")=="way" and m.get("ref") is not None:
            try:
                raw=int(m["ref"])
                if -(2**63)<=raw<2**63:ref=raw
            except (TypeError,ValueError,OverflowError):valid=False
        return {"object_type":m.get("type"),"reference":ref,"valid":valid}
    rels=[{"id":r.osm_id,"tags":r.tags,"members":[member(m) for m in r.members]} for r in dataset.relations.values()]
    # The legacy graph's insertion order comes from this interpreter's set
    # difference. Rust independently checks membership and graph eligibility.
    iteration=[]
    for r in rels:
        if r["tags"].get("type")!="waterway" and "waterway" not in r["tags"]:continue
        members={m["reference"] for m in r["members"] if m["object_type"]=="way" and m["valid"] and m["reference"] in dataset.ways}
        iteration.append({"relation_id":r["id"],"way_ids":list(members-result.main_way_ids)})
    request={"schema_version":34,"mode":"prepare","path":path,"main_way_ids":sorted(result.main_way_ids),
             "distances":[{"node":n,"distance_m":d} for n,d in distances.items()],"river_name":river_name,
             "nodes":[{"id":n.osm_id,"lon":n.lon,"lat":n.lat} for n in dataset.nodes.values()],
             "ways":[{"id":w.osm_id,"nodes":w.node_ids,"tags":w.tags} for w in dataset.ways.values()],
             "relations":rels,"way_iteration":iteration,"geodesic_runtime":geodesic_runtime_contract(),
             "sum_mode":"compensated" if sum([1e16,1.,1.])==1e16+2. else "plain","graphs":[],"views":[]}

    def decode_prepare(v):
        if type(v) is not dict or set(v)!={"schema_version","graphs"} or type(v["schema_version"]) is not int or v["schema_version"]!=1 or type(v["graphs"]) is not list:raise ValueError("invalid transfer graph schema")
        views=[];previous=None
        for frame in v["graphs"]:
            if (type(frame) is not dict or set(frame)!={"relation_id","node_order","edges","components"}
                    or type(frame["relation_id"]) is not int or frame["relation_id"] not in dataset.relations
                    or (previous is not None and frame["relation_id"]<=previous)
                    or any(type(frame[k]) is not list for k in ("node_order","edges","components"))):raise ValueError("invalid transfer graph frame")
            previous=frame["relation_id"];graph=nx.DiGraph()
            for n in frame["node_order"]:
                if type(n) is not int or n not in dataset.nodes or n in graph:raise ValueError("invalid transfer node order")
                graph.add_node(n)
            for e in frame["edges"]:
                if (type(e) is not dict or set(e)!={"a","b","length_m","way_ids"}
                        or type(e["a"]) is not int or type(e["b"]) is not int or e["a"] not in graph or e["b"] not in graph or e["a"]==e["b"]
                        or graph.has_edge(e["a"],e["b"]) or type(e["length_m"]) not in (int,float) or not math.isfinite(e["length_m"]) or e["length_m"]<0
                        or type(e["way_ids"]) is not list or not e["way_ids"] or any(type(i) is not int or i not in dataset.ways for i in e["way_ids"])
                        or e["way_ids"]!=sorted(set(e["way_ids"]))):raise ValueError("invalid transfer graph edge")
                graph.add_edge(e["a"],e["b"],length_m=e["length_m"],way_ids=set(e["way_ids"]))
            seen={};orders=[]
            for i,ns in enumerate(frame["components"]):
                if type(ns) is not list or not ns:raise ValueError("invalid transfer component")
                members=set()
                for n in ns:
                    if type(n) is not int or n not in graph or n in seen:raise ValueError("invalid transfer partition")
                    seen[n]=i;members.add(n)
                orders.append(list(graph.subgraph(members).copy()))
            if set(seen)!=set(graph) or any(seen[a]!=seen[b] for a,b in graph.edges):raise ValueError("incomplete transfer partition")
            views.append({"relation_id":frame["relation_id"],"components":orders})
        return v["graphs"],views
    frames,views=_run(rust_command,"--transfers",request,300,decoder=decode_prepare)
    finish=dict(request,mode="finish",graphs=frames,views=views)
    allowed={f.name for f in fields(RiverBranch)}
    required={f.name for f in fields(RiverBranch) if f.default is MISSING and f.default_factory is MISSING}
    def decode_finish(v):
        if type(v) is not dict or set(v)!={"schema_version","branches","consumed_way_ids"} or type(v["schema_version"]) is not int or v["schema_version"]!=1 or type(v["branches"]) is not list or type(v["consumed_way_ids"]) is not list:raise ValueError("invalid transfer result schema")
        ids=v["consumed_way_ids"]
        if any(type(i) is not int or i not in dataset.ways for i in ids) or ids!=sorted(set(ids)):raise ValueError("invalid transfer consumed Ways")
        branches=[];used=set()
        for c in v["branches"]:
            if (type(c) is not dict or not required<=set(c)<=allowed or c.get("kind")!="transfer" or type(c.get("way_id")) is not int
                    or type(c.get("relation_id")) is not int or c["relation_id"] not in dataset.relations
                    or type(c.get("junction_node_id")) is not int or c["junction_node_id"] not in path
                    or c.get("transfer_role") not in {"source","destination"} or c.get("side") not in {None,"left","right"}
                    or type(c.get("way_ids")) is not list or any(type(i) is not int or i not in dataset.ways for i in c["way_ids"])
                    or c["way_ids"]!=sorted(set(c["way_ids"])) or c["way_id"] not in c["way_ids"]):raise ValueError("invalid transfer branch identity")
            target=c["junction_node_id"];point=dataset.nodes[target]
            if c["junction_km"]!=distances[target]/1000 or c.get("junction_lon")!=point.lon or c.get("junction_lat")!=point.lat:raise ValueError("invalid transfer junction geometry")
            ns=c.get("path_node_ids")
            if (type(ns) is not list or len(ns)<2 or any(type(n) is not int or n not in dataset.nodes for n in ns)
                    or type(c.get("path_length_km")) not in (int,float) or not math.isfinite(c["path_length_km"]) or c["path_length_km"]<0
                    or (c["transfer_role"]=="source" and ns[0]!=target) or (c["transfer_role"]=="destination" and ns[-1]!=target)):
                raise ValueError("invalid directed transfer path")
            expected_role="outlet" if c["transfer_role"]=="source" else "inlet"
            if c.get("connections")!=[{"node_id":target,"km":distances[target]/1000,"role":expected_role}]:raise ValueError("invalid transfer port")
            opposite=c.get("transfer_connections")
            if type(opposite) is not list or not opposite:raise ValueError("missing transfer external ports")
            for external in opposite:
                if (type(external) is not dict or set(external)!={"node_id","object_type","osm_id","name","wikidata_id","waterway_type","role"}
                        or type(external["node_id"]) is not int or external["node_id"] not in dataset.nodes
                        or type(external["osm_id"]) is not int or external["object_type"] not in {"way","relation"}
                        or external["osm_id"] not in (dataset.ways if external["object_type"]=="way" else dataset.relations)
                        or external["role"]!=("destination" if c["transfer_role"]=="source" else "source")
                        or any(external[k] is not None and type(external[k]) is not str for k in ("name","wikidata_id","waterway_type"))):raise ValueError("invalid external transfer metadata")
            c['connections'] = [{key: p[key] for key in ('node_id', 'km', 'role')} for p in c['connections']]
            c['transfer_connections'] = [{key: p[key] for key in ('node_id', 'object_type', 'osm_id', 'name', 'wikidata_id', 'waterway_type', 'role')}
                                         for p in opposite]
            used.update(c["way_ids"]);branches.append(RiverBranch(**c))
        if used!=set(ids):raise ValueError("inconsistent consumed transfer Ways")
        return branches,set(ids)
    actual=_run(rust_command,"--transfers",finish,300,decoder=decode_finish)
    if backend=="compare":
        expected=reference()
        if ([asdict(b) for b in actual[0]],actual[1])!=([asdict(b) for b in expected[0]],expected[1]):raise ValueError("Rust/Python transfer mismatch")
        return expected
    return actual
