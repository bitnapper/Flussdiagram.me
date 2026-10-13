"""Directed side topology, adjacency ties and bounded alternatives."""
from copy import deepcopy
import json
import random
import subprocess
import sys
from types import SimpleNamespace
import networkx as nx
import pytest
from riverfahrplan import side_networks, side_paths_rust
from riverfahrplan.osm import OsmDataset,OsmWay
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def graph_case(case):
    g=nx.DiGraph()
    edges=[(1,10,1.),(10,11,1.),(10,12,1.),(11,13,1.),(12,13,1.),(13,2,1.)]
    main={1,2,3}
    if case=="empty":edges=[]
    if case=="direct":edges=[(1,2,1.),(1,10,1.),(10,2,1.)]
    if case=="single_inner":edges=[(1,10,1.),(10,2,1.)]
    if case=="self_return":edges=[(1,10,1.),(10,1,1.)]
    if case=="no_path":edges=[(1,10,1.),(11,2,1.)]
    if case=="cycle":edges.append((13,10,1.))
    if case=="self_loop":edges.append((12,12,0.))
    if case=="unrelated_cycle":edges += [(50,51,1.),(51,50,1.)]
    if case=="reverse":edges=[(b,a,w) for a,b,w in edges]
    if case=="zero_weight":edges=[(a,b,0.) for a,b,w in edges]
    if case=="unequal":edges[2]=(10,12,.5)
    if case=="incoming_order":edges=[edges[i] for i in [0,2,4,1,3,5]]
    if case=="several_ports":edges += [(3,12,1.),(11,3,1.)]
    if case in {"limit16","limit17","inner80","inner81"}:
        count={"limit16":17,"limit17":18,"inner80":80,"inner81":81}[case]
        if case.startswith("limit"):edges=[(1,10,1.),*[(10,n,1.) for n in range(20,20+count)],*[(n,100,1.) for n in range(20,20+count)],(100,2,1.)]
        else:edges=[(1,10,1.),*[(n,n+1,1.) for n in range(10,10+count-1)],(10+count-1,2,1.)]
    if case=="isolated":g.add_nodes_from([90,91])
    for i,(a,b,w) in enumerate(edges):g.add_edge(a,b,length_m=w,way_ids={100+i,200+i})
    return g,main


@pytest.mark.parametrize("case",["empty","direct","single_inner","self_return","no_path","cycle","self_loop","unrelated_cycle",
                                    "reverse","zero_weight","unequal","incoming_order","several_ports","limit16","limit17","inner80","inner81","isolated"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_paths(case,backend,worker):
    g,main=graph_case(case);before=deepcopy(list(g.edges(data=True)))
    expected=side_networks._directed_side_paths(g,main)
    actual=side_networks._directed_side_paths(g,main,backend=backend,rust_command=worker)
    assert actual==expected
    assert list(g.edges(data=True))==before
    if case=="limit17":assert actual[1][0]["reason"]=="path_limit" and len(actual[0][0]["alternatives"])==16
    if case=="limit16":assert not actual[1] and len(actual[0][0]["alternatives"])==16
    if case in {"inner80","inner81"}:assert bool(actual[1])==(case=="inner81")


@pytest.mark.parametrize("seed",range(12))
def test_random_graphs(seed,worker):
    rng=random.Random(seed)
    for _ in range(20):
        nodes=list(range(10));rng.shuffle(nodes);g=nx.DiGraph();g.add_nodes_from(nodes)
        edges=[(a,b) for a in nodes for b in nodes if a!=b and rng.random()<.15];rng.shuffle(edges)
        for i,(a,b) in enumerate(edges):g.add_edge(a,b,length_m=rng.choice([0.,1.,2.,.1,.3,1e-6]),way_ids={i})
        side_networks._directed_side_paths(g,{0,1,2},backend="compare",rust_command=worker)


@pytest.mark.parametrize("case",["base","excluded","main","pressure","unknown","loop","missing_edge","merged","reverse","zero","large_ids"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_graph(case,backend,worker):
    d=OsmDataset();d.ways[20]=OsmWay(20,[1,10,2],{"waterway":"river"});d.ways[10]=OsmWay(10,[2,10,1],{"waterway":"stream"})
    base=nx.Graph();base.add_edge(1,10,length_m=1.,way_ids={999});base.add_edge(10,2,length_m=2.,way_ids={999})
    result=SimpleNamespace(graph=base,main_way_ids=set());excluded=[]
    if case=="excluded":excluded=[20]
    if case=="main":result.main_way_ids={10,20}
    if case=="pressure":d.ways[20].tags["waterway"]="pressurised"
    if case=="unknown":d.ways[20].tags={}
    if case=="loop":d.ways[20].node_ids=[1,1,10,2];base.add_edge(1,1,length_m=0.,way_ids={20})
    if case=="missing_edge":base.remove_edge(10,2)
    if case=="merged":d.ways[10].node_ids=[1,10,2]
    if case=="reverse":d.ways[20].node_ids.reverse()
    if case=="zero":base[1][10]["length_m"]=0.
    if case=="large_ids":d.ways[2**60]=d.ways.pop(20);d.ways[2**60].osm_id=2**60
    expected=side_networks._non_main_waterway_graph(d,result,excluded)
    actual=side_networks._non_main_waterway_graph(d,result,excluded,backend=backend,rust_command=worker)
    side_paths_rust.assert_graph(expected,actual)


def test_native_blocks_graph_and_path_references(worker,monkeypatch):
    d=full_dataset();result=fixtures.build_graph(d,"Q2")
    expected=fixtures.build_river_model(d,result,"Q2")
    assert any(b.kind=="side_stream" for b in expected.branches)
    def forbidden(*a,**k):raise AssertionError("Python side graph/path executed")
    monkeypatch.setattr(side_networks,"_non_main_waterway_graph_python",forbidden)
    monkeypatch.setattr(side_networks,"_directed_side_paths_python",forbidden)
    actual=fixtures.build_river_model(d,result,"Q2",side_paths_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf(rid,worker,osmium,tmp_path):
    d=full_dataset();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"side.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid)
    expected=fixtures.build_river_model(d,g,rid)
    for backend in ["rust","compare"]:
        assert fixtures.build_river_model(d,g,rid,side_paths_backend=backend,rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,side_paths_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--side-paths-backend","rust"]
    if case=="record":args=["--record",str(out),"--side-paths-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","negative","duplicate_edge","unknown_node","wrong_adjacency","duplicate_node","wrong_mode","nonfinite"])
def test_request_rejection(change,worker,monkeypatch):
    captured=[]
    def capture(command,flag,r,t,**kwargs):captured.append(deepcopy(r));return None
    monkeypatch.setattr(side_paths_rust,"_run",capture)
    g,main=graph_case("base");side_networks._directed_side_paths(g,main,backend="rust",rust_command="capture")
    r=captured[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="negative":r["edges"][0]["length_m"]=-1.
    if change=="duplicate_edge":r["edges"].append(r["edges"][0])
    if change=="unknown_node":r["edges"][0]["b"]=99
    if change=="wrong_adjacency":r["adjacency"][0]["successors"]=[]
    if change=="duplicate_node":r["node_order"].append(r["node_order"][0])
    if change=="wrong_mode":r["mode"]="unknown"
    if change=="nonfinite":r["edges"][0]["length_m"]=float("inf")
    p=subprocess.run([worker,"--side-paths"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout


@pytest.mark.parametrize("change",["schema","extra","bad_path","wrong_length","wrong_ports","duplicate_ports","bad_alternative","bad_diagnostic"])
def test_response_rejection(change,monkeypatch):
    g,main=graph_case("base");candidates,diagnostics=side_networks._directed_side_paths(g,main)
    r={"schema_version":1,"candidates":candidates,"diagnostics":diagnostics}
    if change=="schema":r["schema_version"]=True
    if change=="extra":r["extra"]=0
    if change=="bad_path":candidates[0]["nodes"][1]=99
    if change=="wrong_length":candidates[0]["length_m"]=0.
    if change=="wrong_ports":candidates[0]["outlet"]=False
    if change=="duplicate_ports":candidates.append(deepcopy(candidates[0]))
    if change=="bad_alternative":candidates[0]["alternatives"][0]["nodes"]=candidates[0]["nodes"]
    if change=="bad_diagnostic":diagnostics.append({"reason":"unknown"})
    def corrupt(command,flag,req,t,*,decoder):return decoder(r)
    monkeypatch.setattr(side_paths_rust,"_run",corrupt)
    with pytest.raises(ValueError):side_networks._directed_side_paths(g,main,backend="rust",rust_command="mock")
