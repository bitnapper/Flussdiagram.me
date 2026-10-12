"""Directed ports, relation ranking, bank tolerance and complete model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import math
import random
import subprocess
import sys
from types import SimpleNamespace

import pytest

from riverfahrplan import endpoint_connections, hydrology
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures, module

worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference
continuations = module("endpoint_continuation_fixtures", "test_source_continuation.py")


CASES = ["base","none","main_excluded","mouth_start","mouth_end","source_start","source_interior","source_repeated",
         "one_node","pressure","pressure_competitor","other_external","source_competitor","repeated_mouth","right_bank",
         "collinear","missing_downstream","missing_upstream","single_path","relation","relation_match","relation_qid",
         "relation_name","relation_numeric","index_empty","index_duplicate","empty_metadata","way_name_priority",
         "way_kind_priority","way_id_map","empty_id_map","no_wikidata","coastline","water_area","unknown_linear",
         "fallback_relation","fallback_order","string_member","null_member","same_id","large_id","unnamed",
         "empty_relation_type","non_way_member","extreme_bank"]


def case_data(case):
    d=OsmDataset()
    for n,(x,y) in {1:(0.,0.),2:(0.,-1.),10:(-1.,-1.),11:(1.,-1.),12:(0.,1.),13:(2.,-1.)}.items():
        d.nodes[n]=OsmNode(n,x,y)
    d.ways[9]=OsmWay(9,[1,2],{"waterway":"river","wikidata":"QTEST"})
    d.ways[100]=OsmWay(100,[10,2,11],{"waterway":"river","name":"Unterlauf","wikidata":"QDOWN"})
    d.ways[200]=OsmWay(200,[12,1],{"waterway":"stream","name":"Oberlauf","wikidata":"QUP"})
    path=[2,1]; main={9}; index=None; mapping=None
    if case == "none":d.ways={9:d.ways[9]}
    if case == "main_excluded":main|={100,200}
    if case == "mouth_start":d.ways[100].node_ids=[2,11]
    if case == "mouth_end":d.ways[100].node_ids=[10,2]
    if case == "source_start":d.ways[200].node_ids=[1,12]
    if case == "source_interior":d.ways[200].node_ids=[12,1,13]
    if case == "source_repeated":d.ways[200].node_ids=[1,12,1]
    if case == "one_node":d.ways[100].node_ids=[2];d.ways[200].node_ids=[1]
    if case == "pressure":d.ways[100].tags["waterway"]="pressurised";d.ways[200].tags["waterway"]="pressurised"
    if case in {"pressure_competitor","other_external"}:
        d.ways[100].node_ids=[2,11]
        d.ways[101]=OsmWay(101,[13,2],{"waterway":"pressurised" if case=="pressure_competitor" else "stream"})
    if case == "source_competitor":d.ways[201]=OsmWay(201,[13,1],{"waterway":"ditch"})
    if case == "repeated_mouth":d.ways[100].node_ids=[10,2,11,2,13]
    if case == "right_bank":d.ways[100].node_ids.reverse()
    if case == "collinear":d.nodes[1].lon=1.;d.nodes[1].lat=-1.
    if case == "missing_downstream":del d.nodes[11]
    if case == "missing_upstream":del d.nodes[1]
    if case == "single_path":path=[2]
    rel_cases={"relation","relation_match","relation_qid","relation_name","relation_numeric","index_empty","index_duplicate",
               "empty_metadata","way_name_priority","way_kind_priority","empty_relation_type","same_id"}
    if case in rel_cases:
        d.relations[900]=OsmRelation(900,{"type":"waterway","waterway":"river","name":"Relationsname","wikidata":"QREL"},
                                   [{"type":"way","ref":100},{"type":"way","ref":200}])
    if case in {"relation_match","relation_qid","relation_name","relation_numeric","index_duplicate"}:
        d.relations[800]=deepcopy(d.relations[900]);d.relations[800].osm_id=800
        if case == "relation_match":d.relations[900].tags["wikidata"]="QDOWN"
        if case == "relation_qid":d.relations[800].tags.pop("wikidata")
        if case == "relation_name":d.relations[800].tags.pop("name")
        if case == "index_duplicate":index={100:[d.relations[900],d.relations[900],d.relations[800]],200:[d.relations[900]]}
    if case == "index_empty":index={}
    if case == "empty_metadata":
        for w in [d.ways[100],d.ways[200]]:w.tags.update(name="",wikidata="")
        d.relations[900].tags.update(name="",wikidata="")
    if case == "way_kind_priority":d.relations[900].tags["waterway"]="canal"
    if case == "way_id_map":d.ways[200].tags.pop("wikidata");mapping={200:"WUP"}
    if case == "empty_id_map":d.ways[200].tags.pop("wikidata");mapping={200:""}
    if case == "no_wikidata":d.ways[100].tags.pop("wikidata");d.ways[200].tags.pop("wikidata")
    if case in {"coastline","water_area","unknown_linear"}:
        d.ways[100].tags={"natural":"coastline"} if case=="coastline" else ({"natural":"water","water":"river"} if case=="water_area" else {"waterway":"rapids"})
    if case in {"fallback_relation","fallback_order","string_member","null_member","non_way_member"}:
        d.ways[100].tags={}
        d.relations[900]=OsmRelation(900,{"natural":"water","name":"Mitgliedssee"},[{"type":"way","ref":100}])
        if case == "fallback_order":d.relations[800]=OsmRelation(800,{"natural":"water","name":"Späterer See"},[{"type":"way","ref":100}])
        if case == "string_member":d.relations[900].members[0]["ref"]="100"
        if case == "null_member":d.relations[900].members[0]["ref"]=None
        if case == "non_way_member":d.relations[900].members[0]["type"]="relation"
    if case == "same_id":r=d.relations.pop(900);r.osm_id=100;d.relations[100]=r
    if case == "large_id":w=d.ways.pop(100);w.osm_id=2**60;d.ways[w.osm_id]=w
    if case == "unnamed":d.ways[100].tags.pop("name");d.ways[200].tags.pop("name")
    if case == "empty_relation_type":d.relations[900].tags={"waterway":"","name":"Leere Relationsart"}
    if case == "extreme_bank":
        d.nodes[2].lon=d.nodes[2].lat=-1e308
        d.nodes[11].lon=d.nodes[11].lat=1e308
        d.nodes[1].lon=1e308;d.nodes[1].lat=-1e308
    return d,SimpleNamespace(main_way_ids=main),path,index,mapping


def select(args,mode,backend="python",command=None):
    d,r,p,i,m=args
    return endpoint_connections.select_connection(d,r,p,i,m,mode,backend=backend,rust_command=command,
        reference=(lambda:hydrology._find_mouth_connection_python(d,r,p,i)) if mode=="mouth" else
                  (lambda:hydrology._find_source_continuation_python(d,r,p,i,m)))


@pytest.mark.parametrize("case",CASES)
@pytest.mark.parametrize("mode",["source","mouth"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_exact_connection(case,mode,backend,worker):
    args=case_data(case);before=deepcopy(args[0].to_overpass_json())
    assert select(args,mode,backend,worker)==select(args,mode)
    assert args[0].to_overpass_json()==before


def test_bank_tolerance_and_latitude_scales(worker):
    for latitude in [-90.,-75.,-1.,0.,45.,89.,90.,120.]:
        args=case_data("base");d=args[0]
        d.nodes[2].lat=latitude;d.nodes[11].lat=latitude;d.nodes[11].lon=1e-6
        scale=math.cos(math.radians(latitude))
        threshold=1e-15/(1e-6*scale)
        for delta in [math.nextafter(threshold,-math.inf),threshold,math.nextafter(threshold,math.inf),-threshold,0.]:
            d.nodes[1].lat=latitude+delta
            select(args,"mouth","compare",worker)


def test_200_varied_bank_vectors(worker):
    rng=random.Random(22222)
    for _ in range(200):
        args=case_data("base");d=args[0]
        d.nodes[2].lon=rng.uniform(-150,150);d.nodes[2].lat=rng.uniform(-85,85)
        for node in [d.nodes[1],d.nodes[11]]:
            node.lon=d.nodes[2].lon+rng.uniform(-.1,.1);node.lat=d.nodes[2].lat+rng.uniform(-.1,.1)
        select(args,"mouth","compare",worker)


@pytest.mark.parametrize("mode",["mouth","source"])
def test_native_without_python_selection_or_bank(mode,worker,monkeypatch):
    args=case_data("relation");expected=select(args,mode)
    def forbidden(*args,**kwargs):raise AssertionError("Python endpoint decision executed")
    for name in ["_receiver_bank","waterway_relation_for_ways","_find_mouth_connection_python","_find_source_continuation_python"]:
        monkeypatch.setattr(hydrology,name,forbidden)
    assert select(args,mode,"rust",worker)==expected


def capture_request(monkeypatch):
    capture=[]
    def run(command,mode,request,timeout,**kwargs):capture.append(deepcopy(request));return None
    monkeypatch.setattr(endpoint_connections,"_run",run)
    select(case_data("relation"),"mouth","rust","mock")
    return capture[0]


@pytest.mark.parametrize("change",["schema","mode","extra","empty_path","duplicate_node","duplicate_way","duplicate_relation",
 "bad_main","coordinate","index_unknown","index_duplicate","mapping_duplicate","member_inconsistent"])
def test_request_rejection(change,worker,monkeypatch):
    r=capture_request(monkeypatch)
    if change=="schema":r["schema_version"]=0
    if change=="mode":r["mode"]="nearest"
    if change=="extra":r["extra"]=1
    if change=="empty_path":r["path"]=[]
    if change=="duplicate_node":r["nodes"].append(r["nodes"][0])
    if change=="duplicate_way":r["ways"].append(r["ways"][0])
    if change=="duplicate_relation":r["relations"].append(r["relations"][0])
    if change=="bad_main":r["main_way_ids"]=[9,9]
    if change=="coordinate":r["nodes"][0]["lon"]="nan"
    if change=="index_unknown":r["relation_index"]=[{"way_id":100,"relation_ids":[999]}]
    if change=="index_duplicate":r["relation_index"]=[{"way_id":100,"relation_ids":[]},{"way_id":100,"relation_ids":[]}]
    if change=="mapping_duplicate":r["way_river_ids"]=[{"way_id":200,"river_id":"W1"},{"way_id":200,"river_id":"W2"}]
    if change=="member_inconsistent":r["relations"][0]["members"][0]["direct_reference"]=999
    p=subprocess.run([worker,"--endpoint-connections"],input=json.dumps(r),text=True,capture_output=True)
    assert p.returncode!=0 and not p.stdout


@pytest.mark.parametrize("change",["schema","bool_schema","extra","identity","bool_id","object_type","name","kind","wikidata",
 "river_id","bank","direction","connection","metadata_relation","bool_relation","missing_field"])
def test_response_rejection(change,monkeypatch):
    args=case_data("relation");response={"schema_version":1,"receiver":dict(asdict(select(args,"mouth")),metadata_relation_id=900)}
    if change=="schema":response["schema_version"]=0
    elif change=="bool_schema":response["schema_version"]=True
    elif change=="extra":response["extra"]=1
    elif change=="missing_field":response["receiver"].pop("bank")
    else:
        field={"identity":"osm_id","bool_id":"osm_id","wikidata":"wikidata_id","direction":"flow_direction",
               "connection":"connection_kind","metadata_relation":"metadata_relation_id","bool_relation":"metadata_relation_id"}.get(change,change)
        response["receiver"][field]=True if change in {"bool_id","bool_relation"} else (999 if change in {"identity","metadata_relation"} else "wrong")
    def corrupt(command,mode,r,timeout,*,decoder):return decoder(response)
    monkeypatch.setattr(endpoint_connections,"_run",corrupt)
    with pytest.raises(ValueError):select(args,"mouth","rust","mock")


def test_compare_detects_valid_wrong_bank(monkeypatch):
    args=case_data("base");c=dict(asdict(select(args,"mouth")),metadata_relation_id=None);c["bank"]="right"
    def corrupt(command,mode,r,timeout,*,decoder):return decoder({"schema_version":1,"receiver":c})
    monkeypatch.setattr(endpoint_connections,"_run",corrupt)
    with pytest.raises(ValueError,match="mismatch"):select(args,"mouth","compare","mock")


def test_response_cannot_promote_multiple_source_connections(monkeypatch):
    args=case_data("base");c=dict(asdict(select(args,"source")),metadata_relation_id=None)
    args[0].ways[201]=OsmWay(201,[13,1],{"waterway":"ditch"})
    def corrupt(command,mode,r,timeout,*,decoder):return decoder({"schema_version":1,"receiver":c})
    monkeypatch.setattr(endpoint_connections,"_run",corrupt)
    with pytest.raises(ValueError,match="directed source"):select(args,"source","rust","mock")


@pytest.mark.parametrize("mode",["source","mouth"])
def test_python_default_and_native_failure(mode,monkeypatch):
    args=case_data("base")
    def forbidden(*args,**kwargs):raise AssertionError("native worker requested")
    monkeypatch.setattr(endpoint_connections,"_run",forbidden);assert select(args,mode) is not None
    monkeypatch.undo()
    for backend,command in [("unknown",None),("rust","/nonexistent/worker")]:
        with pytest.raises(ValueError):select(args,mode,backend,command)


def test_standing_area_precedes_native_connection(monkeypatch):
    args=case_data("base");d,r,p,i,_=args
    d.ways[500]=OsmWay(500,[2,10,11,2],{"natural":"water","name":"Mündungssee"})
    def forbidden(*args,**kwargs):raise AssertionError("connection worker requested despite selected area")
    monkeypatch.setattr(endpoint_connections,"_run",forbidden)
    assert hydrology._find_mouth_receiver(d,r,p,i,connections_backend="rust",rust_command="mock").osm_id==500


@pytest.mark.parametrize("case",["no_command","record"])
def test_reference_cli_guard(case,tmp_path):
    path=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--connections-backend","rust"]
    if case=="record":args=["--record",str(path),"--connections-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],text=True,capture_output=True)
    assert p.returncode==2 and not path.exists()


@pytest.mark.parametrize("name,filename,river_id,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,river_id,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,river_id,connections_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case",["base","extra_inflow","reversed","pressure"])
def test_real_pbf_bidirectional_models(case,worker,osmium,tmp_path):
    d=continuations.dataset()
    if case=="extra_inflow":d.ways[30]=OsmWay(30,[4,2],{"waterway":"stream","name":"Zweiter Bach"})
    if case=="reversed":d.ways[10].node_ids.reverse()
    if case=="pressure":d.ways[20].tags["waterway"]="pressurised"
    pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"ports.pbf",osmium)
    loaded=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS)
    for qid in ["Q2138905","Q141638649"]:
        graph=fixtures.build_graph(loaded,qid);expected=fixtures.build_river_model(loaded,graph,qid)
        for backend in ["rust","compare"]:
            actual=fixtures.build_river_model(loaded,graph,qid,connections_backend=backend,rust_command=worker)
            assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("qid",["Q2138905","Q141638649"])
def test_full_model_without_python_endpoint_helpers(qid,worker,monkeypatch):
    d=continuations.dataset();graph=fixtures.build_graph(d,qid);expected=fixtures.build_river_model(d,graph,qid)
    def forbidden(*args,**kwargs):raise AssertionError("Python endpoint helper executed")
    for name in ["_receiver_bank","_find_mouth_connection_python","_find_source_continuation_python"]:monkeypatch.setattr(hydrology,name,forbidden)
    actual=fixtures.build_river_model(d,graph,qid,connections_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()
