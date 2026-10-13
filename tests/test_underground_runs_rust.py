"""Mapped tunnel runs, physical thresholds and exact side projection."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
from types import SimpleNamespace
import networkx as nx
import pytest
from riverfahrplan import hydrology,underground_runs
from riverfahrplan.model import RiverBranch
from riverfahrplan.osm import OsmDataset,OsmWay
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case="base"):
    d=OsmDataset();g=nx.Graph();path=[1,2,3,4,5];dist={n:(n-1)*100. for n in path}
    for wid,tags in {10:{"tunnel":"yes"},20:{},30:{"tunnel":"yes"},40:{"tunnel":"yes"},50:{"tunnel":"yes"}}.items():d.ways[wid]=OsmWay(wid,[],tags)
    for (a,b),wid in zip(zip(path,path[1:]),[10,20,30,40]):g.add_edge(a,b,length_m=100.,way_ids={wid,50})
    result=SimpleNamespace(graph=g,main_way_ids={10,20,30,40})
    branch=RiverBranch(10,"side_stream","Side",1,0.,way_ids=[10,20,30,40],path_node_ids=path,path_length_km=.4,
                       connections=[{"node_id":1,"role":"outlet","km":5.},{"node_id":5,"role":"inlet","km":1.}])
    if case=="full":d.ways[20].tags={"tunnel":"yes"}
    if case=="none":[w.tags.clear() for w in d.ways.values()]
    if case=="culvert":[w.tags.update(tunnel=" CULVERT ",covered="yes",location="underground") for w in d.ways.values()]
    if case=="covered":[w.tags.update(tunnel="no",covered="yes") for w in d.ways.values()]
    if case=="location":[w.tags.update(tunnel="false",location="underground") for w in d.ways.values()]
    if case=="zero_tunnel":[w.tags.update(tunnel="0") for w in d.ways.values()]
    if case=="unicode":[w.tags.update(tunnel="\u001cYES\u0085\u00a0") for w in d.ways.values()]
    if case=="empty_tunnel":[w.tags.update(tunnel="\u001c\u0085\u00a0",covered="YES") for w in d.ways.values()]
    if case=="other_tunnel":[w.tags.update(tunnel="Kelvin") for w in d.ways.values()]
    if case=="mixed_way":result.main_way_ids={20};branch.way_ids=[20]
    if case=="empty_path":path=[];branch.path_node_ids=[]
    if case=="singleton":path=[1];branch.path_node_ids=[1]
    if case=="no_length":branch.path_length_km=None
    if case=="zero_length":branch.path_length_km=0.
    if case=="no_ports":branch.connections=[]
    if case=="missing_inlet":branch.connections.pop()
    if case=="duplicate_roles":branch.connections.append({"node_id":5,"role":"inlet","km":2.})
    if case=="interior_port":branch.connections.append({"node_id":3,"role":"outlet","km":99.})
    if case=="same_port_km":branch.connections[1]["km"]=5.
    if case=="string_port":branch.connections[0]["node_id"]="1"
    if case=="float_port":branch.connections[0]["node_id"]=1.0
    if case=="bool_port":branch.connections[0]["node_id"]=True
    if case=="reverse":path.reverse();branch.path_node_ids=path
    if case=="nonmonotonic":dist={n:400.-dist[n] for n in dist}
    return d,result,path,dist,branch


@pytest.mark.parametrize("case",["base","full","none","culvert","covered","location","zero_tunnel","unicode","empty_tunnel","other_tunnel","mixed_way",
                                    "empty_path","singleton","no_length","zero_length","no_ports","missing_inlet","duplicate_roles","interior_port","same_port_km",
                                    "string_port","float_port","bool_port","reverse","nonmonotonic"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_run_contract(case,backend,worker):
    d,r,path,dist,branch=data(case);before=deepcopy((d.to_overpass_json(),branch.__dict__,dist))
    assert hydrology._main_underground_sections(d,r,path,dist,backend=backend,rust_command=worker)==hydrology._main_underground_sections(d,r,path,dist)
    assert hydrology._side_underground_sections(d,r,branch,backend=backend,rust_command=worker)==hydrology._side_underground_sections(d,r,branch)
    assert (d.to_overpass_json(),branch.__dict__,dist)==before


def test_threshold_neighbours_and_full_tolerance(worker):
    for length in [math.nextafter(150.,-math.inf),150.,math.nextafter(150.,math.inf)]:
        d,r,path,dist,b=data("full");path=path[:2];b.path_node_ids=path;b.path_length_km=length/1000;b.connections[1]["node_id"]=2
        r.graph[1][2]["length_m"]=length;dist[2]=length
        hydrology._main_underground_sections(d,r,path,dist,backend="compare",rust_command=worker)
        hydrology._side_underground_sections(d,r,b,backend="compare",rust_command=worker)
    for delta in [math.nextafter(1.,-math.inf),1.,math.nextafter(1.,math.inf)]:
        d,r,path,dist,b=data("full");b.path_length_km=(400.+delta)/1000
        hydrology._side_underground_sections(d,r,b,backend="compare",rust_command=worker)


def test_generated_tags_lengths_and_ports(worker):
    rng=random.Random(32)
    for _ in range(100):
        d,r,path,dist,b=data()
        for w in d.ways.values():w.tags={"tunnel":rng.choice(["", "yes", "no", "culvert", "YES", "\u001cno\u0085"]),"covered":rng.choice(["yes","no"])}
        for a,c in r.graph.edges:r.graph[a][c]["length_m"]=rng.choice([0.,75.,150.,.1,1e6])
        for c in b.connections:c["km"]=rng.uniform(-10,10)
        hydrology._main_underground_sections(d,r,path,dist,backend="compare",rust_command=worker)
        hydrology._side_underground_sections(d,r,b,backend="compare",rust_command=worker)


def test_native_blocks_python_run_and_tag_helpers(worker,monkeypatch):
    d,r,path,dist,b=data("full");e1=hydrology._main_underground_sections(d,r,path,dist);e2=hydrology._side_underground_sections(d,r,b)
    def forbidden(*a,**k):raise AssertionError("Python underground run executed")
    monkeypatch.setattr(hydrology,"_main_underground_sections_python",forbidden);monkeypatch.setattr(hydrology,"_side_underground_sections_python",forbidden);monkeypatch.setattr(hydrology,"_is_underground",forbidden)
    assert hydrology._main_underground_sections(d,r,path,dist,backend="rust",rust_command=worker)==e1
    assert hydrology._side_underground_sections(d,r,b,backend="rust",rust_command=worker)==e2


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();d.ways[10].tags["tunnel"]="yes";d.ways[11].tags["tunnel"]="yes"
    pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"underground.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid);expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,underground_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python underground run executed")
    monkeypatch.setattr(hydrology,"_main_underground_sections_python",forbidden);monkeypatch.setattr(hydrology,"_side_underground_sections_python",forbidden)
    assert fixtures.build_river_model(d,g,rid,underground_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,underground_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("change",["schema","extra","bool_full","main_full","section_type","bad_number","bad_full_count"])
def test_response_rejection(change,monkeypatch):
    d,r,path,dist,b=data();v={"schema_version":1,"sections":[[.2,.4]],"full":False}
    if change=="schema":v["schema_version"]=True
    if change=="extra":v["extra"]=0
    if change=="bool_full":v["full"]=1
    if change=="main_full":v["full"]=True
    if change=="section_type":v["sections"]={}
    if change=="bad_number":v["sections"][0][0]=True
    if change=="bad_full_count":v["full"]=True;v["sections"]=[]
    def corrupt(command,flag,req,t,*,decoder):return decoder(v)
    monkeypatch.setattr(underground_runs,"_run",corrupt)
    with pytest.raises(ValueError):hydrology._main_underground_sections(d,r,path,dist,backend="rust",rust_command="mock")


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--underground-backend","rust"]
    if case=="record":args=["--record",str(out),"--underground-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","mode","negative_threshold","duplicate_way","duplicate_edge","missing_edge","bad_distance"])
def test_request_rejection(change,worker,monkeypatch):
    d,r,path,dist,b=data();captured=[]
    def capture(command,flag,req,t,**kwargs):captured.append(deepcopy(req));return None
    monkeypatch.setattr(underground_runs,"_run",capture);hydrology._main_underground_sections(d,r,path,dist,backend="rust",rust_command="mock")
    req=captured[0]
    if change=="schema":req["schema_version"]=0
    if change=="extra":req["extra"]=0
    if change=="mode":req["mode"]="unknown"
    if change=="negative_threshold":req["minimum_km"]=-1.
    if change=="duplicate_way":req["ways"].append(req["ways"][0])
    if change=="duplicate_edge":req["edges"].append(req["edges"][0])
    if change=="missing_edge":req["edges"].pop()
    if change=="bad_distance":req["distances"][0]["distance_m"]="bad"
    p=subprocess.run([worker,"--underground-runs"],input=json.dumps(req),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout
