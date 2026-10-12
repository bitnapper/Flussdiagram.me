"""Terminal assignment parity independently of the preceding parent proof."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
import pytest
from riverfahrplan import hydrology, terminal_context
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference


def synthetic(case="base"):
    d=OsmDataset()
    for n,(x,y) in {1:(10.,51.),2:(10.,51.01),3:(10.,51.02),4:(10.01,51.),5:(10.01,51.02),6:(9.99,51.02)}.items():d.nodes[n]=OsmNode(n,x,y)
    d.ways[20]=OsmWay(20,[1,4],{})
    d.ways[10]=OsmWay(10,[1,4],{})
    d.relations[200]=OsmRelation(200,{"name":"Parent","waterway":"river","wikidata":"Q2"},[])
    path=[1,2,3];ctx={"relation_id":200,"route":[3,5,4,1]};ids={20,10,99}
    if case=="empty_tags":d.relations[200].tags={"name":"","waterway":"","wikidata":""}
    if case=="missing_tags":d.relations[200].tags={}
    if case=="sorted_choice":d.ways[10].node_ids=[1,6]
    if case=="first_mouth_visit":d.ways[10].node_ids=[1,1,4]
    if case=="last_contact":d.ways[10].node_ids=[4,1]
    if case=="no_way":ids={99}
    if case=="missing_outer":del d.nodes[5]
    if case=="no_outer":ctx["route"]=[3,2,1]
    if case=="no_source_contact":ctx["route"]=[5,4,1]
    if case=="first_source_visit":ctx["route"]=[3,2,3,5,1]
    if case=="previous_before_next":ctx["route"]=[6,3,5,1]
    if case=="repeated_path":path=[1,2,3,2,3]
    if case=="missing_downstream":del d.nodes[4]
    if case=="missing_upstream":del d.nodes[2];ctx["route"]=[]
    if case=="collinear":d.nodes[4].lon=10.;d.nodes[5].lon=10.
    if case=="extreme":d.nodes[4].lon=1e308;d.nodes[5].lon=1e308;d.nodes[3].lon=-1e308
    if case=="big_ids":
        d.relations[2**60]=d.relations.pop(200);d.relations[2**60].osm_id=2**60;ctx["relation_id"]=2**60
    return d,path,ctx,ids


@pytest.mark.parametrize("case",["base","empty_tags","missing_tags","sorted_choice","first_mouth_visit","last_contact","no_way",
                                    "missing_outer","no_outer","no_source_contact","first_source_visit","previous_before_next",
                                    "repeated_path","missing_downstream","missing_upstream","collinear","extreme","big_ids"])
@pytest.mark.parametrize("mode",["mouth","source"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_context_contract(case,mode,backend,worker):
    args=synthetic(case);before=deepcopy((args[0].to_overpass_json(),args[1:]))
    expected=hydrology.terminal_context_receiver(*args,mode)
    actual=hydrology.terminal_context_receiver(*args,mode,backend=backend,rust_command=worker)
    assert actual==expected
    assert (args[0].to_overpass_json(),args[1:])==before


def test_random_geometry_and_threshold(worker):
    rng=random.Random(28)
    for lat in [-90.,0.,45.,89.,120.]:
        for _ in range(20):
            d,path,ctx,ids=synthetic()
            for n in d.nodes.values():n.lon=rng.uniform(-180,180);n.lat=lat+rng.uniform(-.1,.1)
            for mode in ["mouth","source"]:
                hydrology.terminal_context_receiver(d,path,ctx,ids,mode,backend="compare",rust_command=worker)
    for delta in [math.nextafter(1e-15,-math.inf),1e-15,math.nextafter(1e-15,math.inf)]:
        d,path,ctx,ids=synthetic()
        for n in d.nodes.values():n.lon=0.;n.lat=0.
        d.nodes[2].lat=1.;d.nodes[4].lon=delta
        hydrology.terminal_context_receiver(d,path,ctx,ids,"mouth",backend="compare",rust_command=worker)


def test_native_no_python_assignment(worker,monkeypatch):
    args=synthetic();expected=[hydrology.terminal_context_receiver(*args,m) for m in ["mouth","source"]]
    def forbidden(*a,**k):raise AssertionError("Python terminal assignment executed")
    monkeypatch.setattr(hydrology,"terminal_context_receiver_python",forbidden)
    monkeypatch.setattr(hydrology,"_receiver_bank",forbidden)
    monkeypatch.setattr(hydrology,"branch_side",forbidden)
    for mode,e in zip(["mouth","source"],expected):assert hydrology.terminal_context_receiver(*args,mode,backend="rust",rust_command=worker)==e


@pytest.mark.parametrize("reverse",[False,True])
def test_full_context_model_and_pbf(reverse,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset(reverse)
    pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"context.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS)
    graph=fixtures.build_graph(d,"Q1");expected=fixtures.build_river_model(d,graph,"Q1")
    assert expected.source_donor.osm_id==expected.mouth_receiver.osm_id==200
    assert fixtures.build_river_model(d,graph,"Q1",context_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python terminal assignment executed")
    monkeypatch.setattr(hydrology,"terminal_context_receiver_python",forbidden)
    assert fixtures.build_river_model(d,graph,"Q1",context_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,context_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("change",["schema","extra","bool_id","wrong_parent","wrong_name","bad_bank","bad_flow","wrong_way","source_bank"])
def test_response_rejection(change,monkeypatch):
    args=synthetic();mode="source" if change=="source_bank" else "mouth"
    receiver=hydrology.terminal_context_receiver(*args,mode).__dict__.copy()
    response={"schema_version":1,"receiver":receiver,"receiving_way_id":10 if mode=="mouth" else None}
    if change=="schema":response["schema_version"]=True
    if change=="extra":response["extra"]=0
    if change=="bool_id":receiver["osm_id"]=True
    if change=="wrong_parent":receiver["osm_id"]=201
    if change=="wrong_name":receiver["name"]="Other"
    if change=="bad_bank":receiver["bank"]="up"
    if change=="bad_flow":receiver["flow_direction"]="left"
    if change=="wrong_way":response["receiving_way_id"]=20
    if change=="source_bank":receiver["bank"]="left"
    def corrupt(command,flag,r,t,*,decoder):return decoder(response)
    monkeypatch.setattr(terminal_context,"_run",corrupt)
    with pytest.raises(ValueError):hydrology.terminal_context_receiver(*args,mode,backend="rust",rust_command="mock")


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--context-backend","rust"]
    if case=="record":args=["--record",str(out),"--context-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()
