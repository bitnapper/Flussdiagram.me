"""Directed native transfer graph, contacts, metadata and model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys
import pytest
from riverfahrplan import transfers,transfers_rust
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.stem_rust import stem_positions
from test_passage_nodes_rust import fixtures
from test_transfers import _transfer_data
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case="base"):
    d=OsmDataset();d.merge_json(_transfer_data())
    if case=="reverse":d.ways[200].node_ids.reverse()
    if case=="missing_opposite":del d.ways[300];del d.relations[901]
    if case=="missing_inner":del d.nodes[10]
    if case=="duplicate_nodes":d.ways[200].node_ids=[2,2,10,20,20]
    if case=="string_refs":[m.update(ref=str(m["ref"])) for r in d.relations.values() for m in r.members]
    if case=="float_refs":[m.update(ref=float(m["ref"])+.1) for r in d.relations.values() for m in r.members]
    if case=="duplicate_members":d.relations[902].members*=2
    if case=="no_name":d.relations[902].tags.pop("name");d.ways[200].tags.pop("name")
    if case=="same_name":d.relations[902].tags["name"]="Quellfluss"
    if case=="empty_tags":d.relations[902].tags.update(name="",ref="",wikidata="",waterway="")
    if case=="destination_fill":d.relations[901].tags.pop("name");d.ways[300].tags.pop("name")
    if case=="destination_different":d.relations[902].tags["destination"]="Other"
    if case=="external_way_only":del d.relations[901]
    if case=="pressure_external":d.ways[300].tags["waterway"]="pressurised"
    if case=="pressure_transfer":d.ways[200].tags["waterway"]="pressurised"
    if case=="wrong_relation_type":d.relations[902].tags={"type":"route","name":"Other"}
    if case=="waterway_key_only":d.relations[902].tags.pop("type")
    if case=="returning":d.ways[200].node_ids=[2,10,3]
    if case=="through_contact":d.ways[200].node_ids=[20,10,2,30]
    if case=="cycle":d.ways[200].node_ids=[2,10,20,10]
    if case=="competing_external":d.ways[400]=OsmWay(400,[20,30],{"waterway":"stream","name":"Named"})
    if case=="external_target_rank":d.relations[800]=OsmRelation(800,{"waterway":"river","name":"Wrong","wikidata":"QOTHER"},[{"type":"way","ref":300}])
    if case=="two_components":
        d.nodes[40]=OsmNode(40,10.03,50.01);d.nodes[41]=OsmNode(41,10.04,50.01)
        d.ways[210]=OsmWay(210,[2,40,41],{"waterway":"canal"});d.ways[310]=OsmWay(310,[41,30],{"waterway":"river","name":"Other","wikidata":"QOTHER"});d.relations[902].members.append({"type":"way","ref":210})
    return d


def detect(d,rid,backend,worker):
    result=build_graph(d,rid);main,_,path=select_main_path(result);path,dist=stem_positions(main,path,None)
    return transfers.find_transfers(d,result,path,dist,"Quellfluss" if rid=="QSOURCE" else "Zielbach",backend=backend,rust_command=worker)


@pytest.mark.parametrize("case",["base","reverse","missing_opposite","missing_inner","duplicate_nodes","string_refs","float_refs","duplicate_members","no_name","same_name",
                                    "empty_tags","destination_fill","destination_different","external_way_only","pressure_external","pressure_transfer","wrong_relation_type","waterway_key_only",
                                    "returning","through_contact","cycle","competing_external","external_target_rank","two_components"])
@pytest.mark.parametrize("rid",["QSOURCE","QTARGET"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_transfer_contract(case,rid,backend,worker):
    d=data(case)
    if case=="missing_opposite" and rid=="QTARGET":
        d=data();del d.ways[100];del d.relations[900]
    before=deepcopy(d.to_overpass_json());expected=detect(d,rid,"python",None);actual=detect(d,rid,backend,worker)
    assert [asdict(b) for b in actual[0]]==[asdict(b) for b in expected[0]] and actual[1]==expected[1]
    assert d.to_overpass_json()==before


def test_generated_metadata_and_way_order(worker):
    rng=random.Random(34)
    for _ in range(80):
        d=data()
        for r in d.relations.values():
            for key in ["name","wikidata","ref","destination"]:
                if rng.random()<.5:r.tags[key]=rng.choice(["","X","QSOURCE","QTARGET","Zielbach"])
            rng.shuffle(r.members)
        for w in d.ways.values():
            if w.osm_id==200 and rng.random()<.5:w.node_ids.reverse()
        detect(d,"QSOURCE","compare",worker)


def test_native_blocks_python_detector_graph_path_and_geodesy(worker,monkeypatch):
    d=data();expected=detect(d,"QSOURCE","python",None)
    def forbidden(*a,**k):raise AssertionError("Python transfer algorithm executed")
    for name in ["find_transfers_python","_relation_way_ids","_relation_graph","_external_waterway","_representative_path","_path_length","branch_side"]:monkeypatch.setattr(transfers,name,forbidden)
    monkeypatch.setattr(transfers.GEOD,"inv",forbidden)
    result=fixtures.build_graph(d,"QSOURCE",backend="rust",rust_command=worker);main,_,path=select_main_path(result);path,dist=stem_positions(main,path,None)
    actual=transfers.find_transfers(d,result,path,dist,"Quellfluss",backend="rust",rust_command=worker)
    assert [asdict(b) for b in actual[0]]==[asdict(b) for b in expected[0]] and actual[1]==expected[1]


@pytest.mark.parametrize("rid",["QSOURCE","QTARGET"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=data();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"transfers.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid);expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,transfers_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python transfer detector executed")
    monkeypatch.setattr(transfers,"find_transfers_python",forbidden)
    assert fixtures.build_river_model(d,g,rid,transfers_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,transfers_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--transfers-backend","rust"]
    if case=="record":args=["--record",str(out),"--transfers-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","mode","bad_runtime","bad_iteration","bool_way","duplicate_relation","bool_member"])
def test_request_rejection(change,worker,monkeypatch):
    captured=[]
    def capture(command,flag,r,t,**kwargs):
        captured.append(deepcopy(r));return ([],[]) if r["mode"]=="prepare" else ([],set())
    monkeypatch.setattr(transfers_rust,"_run",capture);detect(data(),"QSOURCE","rust","mock")
    r=captured[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="mode":r["mode"]="unknown"
    if change=="bad_runtime":r["geodesic_runtime"]["version"]="wrong"
    if change=="bad_iteration":r["way_iteration"][0]["way_ids"]=[999]
    if change=="bool_way":r["ways"][0]["id"]=True
    if change=="duplicate_relation":r["relations"].append(r["relations"][0])
    if change=="bool_member":r["relations"][0]["members"][0]["reference"]=True
    p=subprocess.run([worker,"--transfers"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout


@pytest.mark.parametrize("change",["schema","extra","unknown_way","bool_way","bad_role","bad_path","missing_opposite","wrong_consumed"])
def test_response_rejection(change,worker,monkeypatch):
    d=data();branches,ids=detect(d,"QSOURCE","python",None)
    r={"schema_version":1,"branches":[asdict(b) for b in branches],"consumed_way_ids":sorted(ids)}
    if change=="schema":r["schema_version"]=True
    if change=="extra":r["extra"]=0
    if change=="unknown_way":r["branches"][0]["way_id"]=999
    if change=="bool_way":r["branches"][0]["way_id"]=True
    if change=="bad_role":r["branches"][0]["transfer_role"]="unknown"
    if change=="bad_path":r["branches"][0]["path_node_ids"]=[]
    if change=="missing_opposite":r["branches"][0]["transfer_connections"]=[]
    if change=="wrong_consumed":r["consumed_way_ids"]=[]
    original=transfers_rust._run
    def corrupt(command,flag,req,t,*,decoder):
        if req["mode"]=="prepare":return original(command,flag,req,t,decoder=decoder)
        return decoder(r)
    monkeypatch.setattr(transfers_rust,"_run",corrupt)
    with pytest.raises(ValueError):detect(d,"QSOURCE","rust",worker)
