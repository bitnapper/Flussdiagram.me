"""Native exact PROJ geodesy, relation components and short-circuit tunnel flags."""
from copy import deepcopy
import json
import math
import networkx as nx
import random
import subprocess
import sys
import pytest
from riverfahrplan import hydrology,underground_flags
from riverfahrplan.graph import GEOD
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case="base"):
    d=OsmDataset()
    for n,(lon,lat) in {1:(10.,51.),2:(10.001,51.),3:(10.002,51.),4:(10.003,51.),5:(11.,51.),6:(11.001,51.)}.items():d.nodes[n]=OsmNode(n,lon,lat)
    d.ways[10]=OsmWay(10,[1,2],{"waterway":"stream","tunnel":"yes"})
    d.ways[20]=OsmWay(20,[2,3,4],{"waterway":"stream","tunnel":"yes"})
    d.ways[30]=OsmWay(30,[5,6],{"waterway":"stream","tunnel":"yes"})
    rel=OsmRelation(900,{"type":"waterway","waterway":"stream"},[{"type":"way","ref":i} for i in [10,20,30]])
    d.relations[900]=rel;way=d.ways[10]
    if case=="long_way":way.node_ids=[1,2,3,4]
    if case=="surface_way":way.tags["tunnel"]="no"
    if case=="culvert":[w.tags.update(tunnel="culvert",covered="yes") for w in d.ways.values()]
    if case=="covered":[w.tags.update(tunnel="no",covered="yes") for w in d.ways.values()]
    if case=="missing_middle":del d.nodes[2]
    if case=="duplicate_node":way.node_ids=[1,1,2,2]
    if case=="duplicate_members":rel.members*=2
    if case=="reverse_member":d.ways[40]=OsmWay(40,[4,3,2],{"tunnel":"yes"});rel.members.append({"type":"way","ref":40})
    if case=="missing_way":rel.members.append({"type":"way","ref":999})
    if case=="node_member":rel.members.append({"type":"node","ref":"ignored"})
    if case=="string_members":[m.update(ref=str(m["ref"])) for m in rel.members]
    if case=="float_members":[m.update(ref=float(m["ref"])+.1) for m in rel.members]
    if case=="empty_members":rel.members=[]
    if case in {"side_stream","anabranch","tributary"}:rel.members[1]["role"]=case
    if case=="surface_relation":[w.tags.update(tunnel="no") for w in d.ways.values()]
    if case=="no_relation":rel=None
    if case=="short_circuit":way.node_ids=[1,2,3,4];d.relations[900].members=[{"type":"way","ref":"invalid"}]
    return d,way,rel


@pytest.mark.parametrize("case",["base","long_way","surface_way","culvert","covered","missing_middle","duplicate_node","duplicate_members","reverse_member",
                                    "missing_way","node_member","string_members","float_members","empty_members","side_stream","anabranch","tributary","surface_relation","no_relation","short_circuit"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_flag_contract(case,backend,worker):
    d,way,rel=data(case);before=deepcopy(d.to_overpass_json())
    assert hydrology._long_underground_way(d,way,backend=backend,rust_command=worker)==hydrology._long_underground_way(d,way)
    if case!="short_circuit":assert hydrology._long_underground_relation_section(d,rel,backend=backend,rust_command=worker)==hydrology._long_underground_relation_section(d,rel)
    assert hydrology._branch_is_underground(d,way,rel,backend=backend,rust_command=worker)==hydrology._branch_is_underground(d,way,rel)
    assert d.to_overpass_json()==before


def test_exact_geodesic_thresholds_on_300_vectors(worker,monkeypatch):
    rng=random.Random(31)
    for _ in range(300):
        d=OsmDataset();lon,lat=rng.uniform(-180,180),rng.uniform(-89,89)
        x,y,_=GEOD.fwd(lon,lat,rng.uniform(-180,180),rng.choice([149.999999999,150.,150.000000001,1e3,1e6]))
        d.nodes[1]=OsmNode(1,lon,lat);d.nodes[2]=OsmNode(2,x,y);d.ways[10]=OsmWay(10,[1,2],{"tunnel":"yes"})
        hydrology._long_underground_way(d,d.ways[10],backend="compare",rust_command=worker)
        limit=abs(GEOD.inv(lon,lat,x,y)[2])/1000
        for threshold in [math.nextafter(limit,-math.inf),limit,math.nextafter(limit,math.inf)]:
            monkeypatch.setattr(hydrology,"MIN_UNDERGROUND_KM",threshold)
            hydrology._long_underground_way(d,d.ways[10],backend="compare",rust_command=worker)


def test_native_blocks_python_geometry_flags_and_geod(worker,monkeypatch):
    args=data();expected=hydrology._branch_is_underground(*args)
    def forbidden(*a,**k):raise AssertionError("Python underground geometry executed")
    monkeypatch.setattr(hydrology,"_long_underground_way_python",forbidden);monkeypatch.setattr(hydrology,"_long_underground_relation_section_python",forbidden);monkeypatch.setattr(hydrology,"_branch_is_underground_python",forbidden);monkeypatch.setattr(hydrology,"_is_underground",forbidden)
    monkeypatch.setattr(hydrology.GEOD,"inv",forbidden)
    assert hydrology._branch_is_underground(*args,backend="rust",rust_command=worker)==expected


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();d.ways[30].tags["tunnel"]="yes"
    pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"flags.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid);expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,underground_flags_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python underground flag executed")
    monkeypatch.setattr(hydrology,"_branch_is_underground_python",forbidden)
    assert fixtures.build_river_model(d,g,rid,underground_flags_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,underground_flags_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case",["missing_runtime","wrong_version"])
def test_strict_runtime_failure(case,worker,monkeypatch):
    library,version=underground_flags.proj_runtime()
    monkeypatch.setattr(underground_flags,"proj_runtime",lambda:("/absent/runtime" if case=="missing_runtime" else library,"invalid" if case=="wrong_version" else version))
    with pytest.raises(ValueError):hydrology._branch_is_underground(*data(),backend="rust",rust_command=worker)


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--underground-flags-backend","rust"]
    if case=="record":args=["--record",str(out),"--underground-flags-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","kind","bool_way","duplicate_node","bad_ellipsoid","bad_version","bool_member"])
def test_request_rejection(change,worker,monkeypatch):
    captured=[]
    def capture(command,flag,r,t,**kwargs):captured.append(deepcopy(r));return False,nx.Graph()
    monkeypatch.setattr(underground_flags,"_run",capture);hydrology._branch_is_underground(*data(),backend="rust",rust_command="mock")
    r=captured[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="kind":r["kind"]="unknown"
    if change=="bool_way":r["way_id"]=True
    if change=="duplicate_node":r["nodes"].append(r["nodes"][0])
    if change=="bad_ellipsoid":r["a"]=-1.
    if change=="bad_version":r["proj_version"]="wrong"
    if change=="bool_member":r["relations"][0]["members"][0]["reference"]=True
    p=subprocess.run([worker,"--underground-flags"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout


def test_disjoint_component_view_history_at_exact_sum_threshold(worker,monkeypatch):
    rng=random.Random(33)
    for _ in range(30):
        d=OsmDataset();members=[];segments=[]
        for group in range(rng.randrange(2,8)):
            ids=[(group*100+i)*8 for i in range(rng.randrange(2,7))]
            for i,n in enumerate(ids):d.nodes[n]=OsmNode(n,10.+group*.1+i*.0001,51.)
            wid=1000+group;d.ways[wid]=OsmWay(wid,ids,{"tunnel":"yes"});members.append({"type":"way","ref":wid})
            segments.extend((a,b) for a,b in zip(ids,ids[1:]))
        rng.shuffle(members);rel=OsmRelation(900,{},members);d.relations[900]=rel
        graph=nx.Graph()
        for m in members:
            w=d.ways[m["ref"]]
            for a,b in zip(w.node_ids,w.node_ids[1:]):
                na,nb=d.nodes[a],d.nodes[b];graph.add_edge(a,b,length_m=abs(GEOD.inv(na.lon,na.lat,nb.lon,nb.lat)[2]))
        cutoff=max(sum(e["length_m"] for _,_,e in graph.subgraph(ns).edges(data=True)) for ns in nx.connected_components(graph))/1000
        for limit in [math.nextafter(cutoff,-math.inf),cutoff,math.nextafter(cutoff,math.inf)]:
            monkeypatch.setattr(hydrology,"MIN_UNDERGROUND_KM",limit)
            hydrology._long_underground_relation_section(d,rel,backend="compare",rust_command=worker)
