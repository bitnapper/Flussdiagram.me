"""Whole-route membership, relation ranking and side metadata parity."""
from copy import deepcopy
import json
import random
import subprocess
import sys
import networkx as nx
import pytest
from riverfahrplan import side_networks,side_metadata
from riverfahrplan.osm import OsmDataset,OsmWay,OsmRelation
from riverfahrplan.water_features import waterway_relation_index
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case="base"):
    d=OsmDataset();g=nx.DiGraph()
    for a,b,wid in [(1,10,10),(10,2,20),(3,11,30),(11,4,40),(1,12,10),(12,2,20),(1,13,50),(13,2,60)]:g.add_edge(a,b,way_ids={wid},length_m=1.)
    for wid,tag in {10:{"waterway":"river","name":"A","wikidata":"Q10","ref":"W10"},20:{"waterway":"stream","wikidata":"Q20"},30:{"waterway":"canal","name":"B","wikidata":"Q30"},40:{"waterway":"stream"},50:{"waterway":"fish_pass","wikidata":"Q50"},60:{"waterway":"stream","ref":"W60"}}.items():d.ways[wid]=OsmWay(wid,[],tag)
    d.relations[900]=OsmRelation(900,{"type":"waterway","waterway":"river","name":"Network","wikidata":"QREL","ref":"R900"},[{"type":"way","ref":i} for i in d.ways])
    paths=[{"nodes":[1,10,2],"length_m":2.,"alternatives":[{"nodes":[1,12,2],"opaque":"same"},{"nodes":[1,13,2],"opaque":"foreign"}],"opaque":"keep"},
           {"nodes":[3,11,4],"length_m":2.,"alternatives":[]}]
    name="Main";index=None
    if case in {"no_relation","single_anonymous","multi_anonymous","interior_identity","way_case"}:d.relations.clear()
    if case=="single_anonymous":paths=paths[:1];g[10][2]["way_ids"]={10};d.ways[10].tags={"waterway":"stream"}
    if case in {"multi_anonymous","interior_identity"}:
        paths=paths[:1];d.ways[10].tags={"waterway":"river"}
        if case=="interior_identity":d.ways[20].tags["name"]="Inner"
    if case=="way_case":name="a"
    if case=="partial_members":d.relations[900].members=[{"type":"way","ref":i} for i in [10,20]]
    if case=="reject_all":d.relations[900].members=[{"type":"way","ref":10}]
    if case=="empty_members":d.relations[900].members=[];index={10:[d.relations[900]]}
    if case=="string_members":d.relations[900].members=[{"type":"way","ref":str(i)} for i in d.ways]
    if case=="float_members":d.relations[900].members=[{"type":"way","ref":float(i)} for i in d.ways]
    if case=="null_members":d.relations[900].members=[{"type":"way","ref":None}];index={10:[d.relations[900]]}
    if case=="other_members":d.relations[900].members.append({"type":"node","ref":"ignored"})
    if case=="duplicate_members":d.relations[900].members*=2
    if case=="duplicate_paths":paths.append(paths[0])
    if case=="duplicate_alternatives":paths[0]["alternatives"].append(paths[0]["alternatives"][0])
    if case=="same_name":name="Network"
    if case=="name_case":name="network"
    if case=="empty_tags":d.relations[900].tags={"type":"waterway","name":"","waterway":"","wikidata":"","ref":""}
    if case=="no_names":
        d.relations[900].tags.pop("name");[w.tags.pop("name",None) for w in d.ways.values()]
    if case=="no_wikidata":
        d.relations[900].tags.pop("wikidata");[w.tags.pop("wikidata",None) for w in d.ways.values()]
    if case=="no_types":
        d.relations[900].tags.pop("waterway");[w.tags.pop("waterway",None) for w in d.ways.values()]
    if case=="no_refs":
        d.relations[900].tags.pop("ref");[w.tags.pop("ref",None) for w in d.ways.values()]
    if case=="large_relation":d.relations[2**60]=d.relations.pop(900);d.relations[2**60].osm_id=2**60
    if case.startswith("rank_"):
        other=deepcopy(d.relations[900]);other.osm_id=901;d.relations[901]=other
        if case=="rank_target":other.tags["wikidata"]="Q10"
        if case=="rank_wikidata":d.relations[900].tags.pop("wikidata")
        if case=="rank_name":d.relations[900].tags.pop("name")
        if case=="rank_overlap":d.relations[900].members=[{"type":"way","ref":10}]
        if case=="rank_duplicate_index":index=waterway_relation_index(d);index[10].append(other)
    return d,g,paths,name,index


@pytest.mark.parametrize("case",["base","no_relation","single_anonymous","multi_anonymous","interior_identity","way_case","partial_members","reject_all",
                                    "empty_members","string_members","float_members","null_members","other_members","duplicate_members","duplicate_paths","duplicate_alternatives",
                                    "same_name","name_case","empty_tags","no_names","no_wikidata","no_types","no_refs","large_relation",
                                    "rank_target","rank_wikidata","rank_name","rank_overlap","rank_duplicate_index","rank_id"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_metadata_contract(case,backend,worker):
    args=data(case);before=deepcopy((args[0].to_overpass_json(),args[2],list(args[1].edges(data=True))))
    expected=side_networks.side_network_metadata(*args)
    actual=side_networks.side_network_metadata(*args,backend=backend,rust_command=worker)
    assert actual==expected and actual["relation"] is expected["relation"]
    for key in ["paths","alternatives"]:assert all(a is b for a,b in zip(actual[key],expected[key]))
    assert (args[0].to_overpass_json(),args[2],list(args[1].edges(data=True)))==before
    if case=="multi_anonymous":assert not actual["published"] and actual["way_ids"]=={10,20}


def test_generated_tags_and_memberships(worker):
    rng=random.Random(30)
    for _ in range(100):
        d,g,paths,name,index=data()
        for obj in [*d.ways.values(),*d.relations.values()]:
            for key in ["name","ref","wikidata","waterway"]:
                if rng.random()<.5:obj.tags[key]=rng.choice(["","X","Q10","fish_pass","Main"])
                if rng.random()<.2:obj.tags.pop(key,None)
        d.relations[900].members=[m for m in d.relations[900].members if rng.random()<.8]
        side_networks.side_network_metadata(d,g,paths,name,index,backend="compare",rust_command=worker)


def test_native_without_python_metadata_and_relation_rank(worker,monkeypatch):
    args=data();expected=side_networks.side_network_metadata(*args)
    def forbidden(*a,**k):raise AssertionError("Python side metadata/rank executed")
    monkeypatch.setattr(side_networks,"side_network_metadata_python",forbidden)
    monkeypatch.setattr(side_networks,"waterway_relation_for_ways",forbidden)
    actual=side_networks.side_network_metadata(*args,backend="rust",rust_command=worker)
    assert actual==expected and actual["relation"] is expected["relation"]


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"metadata.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid)
    expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,side_metadata_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python side metadata executed")
    monkeypatch.setattr(side_networks,"side_network_metadata_python",forbidden)
    assert fixtures.build_river_model(d,g,rid,side_metadata_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,side_metadata_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("change",["schema","extra","bool_id","unknown_relation","wrong_positions","bool_position","wrong_alt","wrong_way","wrong_outlet","wrong_publish","bad_metadata"])
def test_response_rejection(change,monkeypatch):
    r={"schema_version":1,"relation_id":900,"path_indices":[0,1],"alternative_indices":[[0,0],[0,1]],"way_ids":[10,20,30,40,50,60],"outlet_way_ids":[10,30],"published":True,"metadata":{"label":"Network","name_source":"relation","waterway_type":"fish_pass","ref":"R900","wikidata_id":"QREL"}}
    if change=="schema":r["schema_version"]=True
    if change=="extra":r["extra"]=0
    if change=="bool_id":r["relation_id"]=True
    if change=="unknown_relation":r["relation_id"]=999
    if change=="wrong_positions":r["path_indices"]=[1,0]
    if change=="bool_position":r["path_indices"]=[False,1]
    if change=="wrong_alt":r["alternative_indices"]=[[0,1],[0,0]]
    if change=="wrong_way":r["way_ids"].pop()
    if change=="wrong_outlet":r["outlet_way_ids"]=[10]
    if change=="wrong_publish":r["published"]=False
    if change=="bad_metadata":r["metadata"]["label"]=True
    def corrupt(command,flag,req,t,*,decoder):return decoder(r)
    monkeypatch.setattr(side_metadata,"_run",corrupt)
    with pytest.raises(ValueError):side_networks.side_network_metadata(*data(),backend="rust",rust_command="mock")


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--side-metadata-backend","rust"]
    if case=="record":args=["--record",str(out),"--side-metadata-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","empty_paths","short_path","duplicate_edge","unknown_index","bool_member","duplicate_way"])
def test_request_rejection(change,worker,monkeypatch):
    captured=[]
    def capture(command,flag,r,t,**kwargs):captured.append(deepcopy(r));return None
    monkeypatch.setattr(side_metadata,"_run",capture);side_networks.side_network_metadata(*data(),backend="rust",rust_command="mock")
    r=captured[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="empty_paths":r["paths"]=[]
    if change=="short_path":r["paths"][0]["nodes"]=[1]
    if change=="duplicate_edge":r["edges"].append(r["edges"][0])
    if change=="unknown_index":r["relation_index"]=[{"way_id":10,"relation_ids":[999]}]
    if change=="bool_member":r["relations"][0]["members"][0]["direct_reference"]=True
    if change=="duplicate_way":r["ways"].append(r["ways"][0])
    p=subprocess.run([worker,"--side-metadata"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout
