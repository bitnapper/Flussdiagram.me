"""Stable side ports, first maximal representative and alternate segments."""
from copy import deepcopy
import json
import random
import subprocess
import sys
import networkx as nx
import pytest
from riverfahrplan import side_networks,side_routes
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case="base"):
    g=nx.DiGraph()
    for a,b,wid in [(1,10,10),(10,11,20),(11,2,30),(1,12,40),(12,11,50),(10,13,60),(13,11,70),(3,14,80),(14,4,90),(11,12,40),(12,10,50)]:g.add_edge(a,b,length_m=1000.,way_ids={wid})
    paths=[{"nodes":[1,10,11,2],"outlet":1,"inlet":2,"length_m":3000.,"opaque":"first"},
           {"nodes":[3,14,4],"outlet":3,"inlet":4,"length_m":2000.,"opaque":"second"}]
    alternatives=[{"nodes":[1,12,11,2]},{"nodes":[1,10,13,11,2]}]
    index={2:0,4:1,3:2,1:3};dist={2:0.,4:1000.,3:2000.,1:3000.}
    if case=="equal_representative":paths[1]["length_m"]=3000.
    if case=="second_representative":paths[1]["length_m"]=4000.
    if case=="same_ports":paths[1]=dict(paths[0],nodes=[1,12,11,2])
    if case=="duplicate_object":paths.append(paths[0])
    if case=="no_alternatives":alternatives=[]
    if case=="same_primary":alternatives=[{"nodes":paths[0]["nodes"]}]
    if case=="new_first":alternatives=[{"nodes":[12,11,2]}]
    if case=="new_last":alternatives=[{"nodes":[1,10,13]}]
    if case=="reverse_alternate":alternatives=[{"nodes":[11,12,10]}]
    if case=="duplicate_alternative":alternatives.append(alternatives[0])
    if case=="same_section_identity":g[10][13]["way_ids"]={40};g[13][11]["way_ids"]={50};alternatives.append(alternatives[1])
    if case=="equal_km":dist={n:0. for n in dist}
    if case=="nonmonotonic_km":dist={2:3000.,4:-1000.,3:0.,1:1000.}
    if case=="index_ties":index={n:0 for n in index};dist={n:0. for n in dist}
    if case=="zero_span":g[1][10]["length_m"]=0.;g[10][11]["length_m"]=0.
    if case=="float_sequence":g[1][10]["length_m"]=1e16;g[10][11]["length_m"]=1.;g[11][2]["length_m"]=1.
    if case=="repeated_primary":g.add_edge(11,10,length_m=1000.,way_ids={20});paths[0]["nodes"]=[1,10,11,10,11,2]
    if case=="repeated_alternate":g.add_edge(12,1,length_m=1000.,way_ids={40});alternatives[0]["nodes"]=[1,12,1,12,11,2]
    return g,paths,alternatives,index,dist


@pytest.mark.parametrize("case",["base","equal_representative","second_representative","same_ports","duplicate_object","no_alternatives","same_primary",
                                    "new_first","new_last","reverse_alternate","duplicate_alternative","same_section_identity","equal_km","nonmonotonic_km","index_ties",
                                    "zero_span","float_sequence","repeated_primary","repeated_alternate"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_route_contract(case,backend,worker):
    args=data(case);before=deepcopy(args[1:]);expected=side_networks.side_network_routes(*args)
    actual=side_networks.side_network_routes(*args,backend=backend,rust_command=worker)
    assert actual==expected and actual["representative_path"] is expected["representative_path"] and actual["side_path"] is expected["side_path"]
    assert args[1:]==before
    if case=="equal_representative":assert actual["representative_path"] is args[1][0]


def test_random_edge_weights_and_alternate_order(worker):
    rng=random.Random(31)
    for _ in range(150):
        g,paths,alternatives,index,dist=data()
        for a,b in g.edges:g[a][b]["length_m"]=rng.choice([0.,1.,.1,1e16,1e-6,1000.])
        for p in paths:p["length_m"]=rng.choice([0.,1.,2.,3.])
        rng.shuffle(paths);rng.shuffle(alternatives)
        side_networks.side_network_routes(g,paths,alternatives,index,dist,backend="compare",rust_command=worker)


def test_native_without_python_route_assembly(worker,monkeypatch):
    args=data();expected=side_networks.side_network_routes(*args)
    def forbidden(*a,**k):raise AssertionError("Python side routes executed")
    monkeypatch.setattr(side_networks,"side_network_routes_python",forbidden)
    actual=side_networks.side_network_routes(*args,backend="rust",rust_command=worker)
    assert actual==expected and actual["representative_path"] is expected["representative_path"]


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"routes.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid)
    expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,side_routes_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python side routes executed")
    monkeypatch.setattr(side_networks,"side_network_routes_python",forbidden)
    actual=fixtures.build_river_model(d,g,rid,side_metadata_backend="rust",side_routes_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,side_routes_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("change",["schema","extra","bool_junction","bad_representative","bool_representative","bad_side_path","bad_connections","duplicate_section","bad_km","bad_way"])
def test_response_rejection(change,monkeypatch):
    args=data();e=side_networks.side_network_routes(*args)
    r={"schema_version":1,"connections":deepcopy(e["connections"]),"junction":e["junction"],"rejoin":e["rejoin"],"representative_index":0,"side_path_index":0,"side_paths":deepcopy(e["side_paths"])}
    if change=="schema":r["schema_version"]=True
    if change=="extra":r["extra"]=0
    if change=="bool_junction":r["junction"]=False
    if change=="bad_representative":r["representative_index"]=1
    if change=="bool_representative":r["representative_index"]=False
    if change=="bad_side_path":r["side_path_index"]=1
    if change=="bad_connections":r["connections"].reverse()
    if change=="duplicate_section":r["side_paths"].append(r["side_paths"][0])
    if change=="bad_km":r["side_paths"][0]["end_distance_km"]=99.
    if change=="bad_way":r["side_paths"][0]["way_ids"]=[999]
    def corrupt(command,flag,req,t,*,decoder):return decoder(r)
    monkeypatch.setattr(side_routes,"_run",corrupt)
    with pytest.raises(ValueError):side_networks.side_network_routes(*args,backend="rust",rust_command="mock")


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--side-routes-backend","rust"]
    if case=="record":args=["--record",str(out),"--side-routes-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","empty","negative_edge","unknown_edge","bad_ports","duplicate_distance","bool_index"])
def test_request_rejection(change,worker,monkeypatch):
    captured=[]
    def capture(command,flag,r,t,**kwargs):captured.append(deepcopy(r));return None
    monkeypatch.setattr(side_routes,"_run",capture);side_networks.side_network_routes(*data(),backend="rust",rust_command="mock")
    r=captured[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="empty":r["paths"]=[]
    if change=="negative_edge":r["edges"][0]["length_m"]=-1.
    if change=="unknown_edge":r["paths"][0]["nodes"][1]=999
    if change=="bad_ports":r["outlet_order"]=[1]
    if change=="duplicate_distance":r["distances"].append(r["distances"][0])
    if change=="bool_index":r["main_index"][0]["index"]=True
    p=subprocess.run([worker,"--side-routes"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout
