"""Transfer donor evidence, input-position identity and full model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import sys

import pytest

from riverfahrplan import hydrology, transfer_donor
from riverfahrplan.model import MouthReceiver, RiverBranch
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference

CASES=["base","empty","no_receiver","relation_receiver","unnamed_receiver","empty_receiver_name","same_node",
       "wrong_kind","no_relation","unnamed_branch","empty_label","target_name","receiver_name","case_sensitive",
       "whitespace_name","wrong_junction","wrong_rejoin","missing_receiver_way","empty_path","wrong_path_end",
       "reverse_path","no_connections","reverse_roles","missing_outlet","missing_inlet","wrong_role_case",
       "duplicate_roles","intermediate_role","string_node","float_node","boolean_node","null_node","large_ids",
       "duplicate_object","duplicate_value","two_donors","invalid_before","invalid_after","oversized_node"]


def case_data(case):
    source,mouth=1,2;receiver=MouthReceiver("way",100,"Oker","river");name="Eckergraben"
    b=RiverBranch(10,"side_stream","Ecker",mouth,0.,rejoin_node_id=source,relation_id=900,
                  way_ids=[10,100],path_node_ids=[source,5,mouth],
                  connections=[{"node_id":source,"role":"outlet"},{"node_id":mouth,"role":"inlet"}])
    branches=[b]
    if case=="empty":branches=[]
    if case=="no_receiver":receiver=None
    if case=="relation_receiver":receiver.object_type="relation"
    if case=="unnamed_receiver":receiver.name=None
    if case=="empty_receiver_name":receiver.name=""
    if case=="same_node":source=mouth
    if case=="wrong_kind":b.kind="transfer"
    if case=="no_relation":b.relation_id=None
    if case=="unnamed_branch":b.label=None
    if case=="empty_label":b.label=""
    if case=="target_name":b.label=name
    if case=="receiver_name":b.label=receiver.name
    if case=="case_sensitive":b.label=name.upper()
    if case=="whitespace_name":b.label=" "+name
    if case=="wrong_junction":b.junction_node_id=7
    if case=="wrong_rejoin":b.rejoin_node_id=7
    if case=="missing_receiver_way":b.way_ids=[10]
    if case=="empty_path":b.path_node_ids=[]
    if case=="wrong_path_end":b.path_node_ids[-1]=7
    if case=="reverse_path":b.path_node_ids.reverse()
    if case=="no_connections":b.connections=[]
    if case=="reverse_roles":b.connections[0]["role"]="inlet";b.connections[1]["role"]="outlet"
    if case=="missing_outlet":b.connections.pop(0)
    if case=="missing_inlet":b.connections.pop()
    if case=="wrong_role_case":b.connections[0]["role"]="Outlet"
    if case=="duplicate_roles":b.connections*=2
    if case=="intermediate_role":b.connections.append({"node_id":5,"role":"outlet"})
    if case=="string_node":b.connections[0]["node_id"]="1"
    if case=="float_node":b.connections[0]["node_id"]=1.0
    if case=="boolean_node":b.connections[0]["node_id"]=True
    if case=="null_node":b.connections[0]["node_id"]=None
    if case=="large_ids":
        source,mouth=2**60,2**60+1;b.junction_node_id=mouth;b.rejoin_node_id=source
        b.path_node_ids=[source,5,mouth];b.connections=[{"node_id":source,"role":"outlet"},{"node_id":mouth,"role":"inlet"}]
    if case=="oversized_node":
        source=-(2**63);b.rejoin_node_id=source;b.path_node_ids[0]=source
        b.connections[0]["node_id"]=source-1
    if case=="duplicate_object":branches=[b,b]
    if case=="duplicate_value":branches=[b,deepcopy(b)]
    if case=="two_donors":other=deepcopy(b);other.relation_id=901;other.label="Anderer Fluss";branches.append(other)
    if case in {"invalid_before","invalid_after"}:
        other=deepcopy(b);other.kind="tributary"
        branches=[other,b] if case=="invalid_before" else [b,other]
    return branches,source,mouth,receiver,name


def select(args,backend="python",command=None):
    return hydrology.terminal_diversion_donor(*args,backend=backend,rust_command=command)


@pytest.mark.parametrize("case",CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_exact_donor_identity(case,backend,worker):
    args=case_data(case);before=deepcopy([[asdict(b) for b in args[0]],asdict(args[3]) if args[3] else None])
    assert select(args,backend,worker) is select(args)
    assert [[asdict(b) for b in args[0]],asdict(args[3]) if args[3] else None]==before


def test_native_keeps_original_branch_and_all_unserialized_fields(worker,monkeypatch):
    args=case_data("invalid_before");branch=args[0][1]
    branch.side_tributaries=[RiverBranch(99,"tributary","Nebenbach",5,1.)]
    branch.qa_flags=["keep"];branch.river_id="QKEEP"
    def forbidden(*args,**kwargs):raise AssertionError("Python donor classifier executed")
    monkeypatch.setattr(hydrology,"terminal_diversion_donor_python",forbidden)
    actual=select(args,"rust",worker)
    assert actual is branch and actual.side_tributaries is branch.side_tributaries
    assert actual.qa_flags==["keep"] and actual.river_id=="QKEEP"


def capture_request(monkeypatch):
    captured=[]
    def capture(command,mode,r,timeout,**kwargs):captured.append(deepcopy(r));return None
    monkeypatch.setattr(transfer_donor,"_run",capture);select(case_data("base"),"rust","mock")
    return captured[0]


@pytest.mark.parametrize("change",["schema","extra","bool_id","branch_extra","receiver_extra","role_type","node_array"])
def test_request_rejection(change,worker,monkeypatch):
    r=capture_request(monkeypatch)
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=1
    if change=="bool_id":r["source_node_id"]=True
    if change=="branch_extra":r["branches"][0]["extra"]=1
    if change=="receiver_extra":r["mouth_receiver"]["extra"]=1
    if change=="role_type":r["branches"][0]["connections"][0]["role"]=True
    if change=="node_array":r["branches"][0]["connections"][0]["node_id"]=[1]
    p=subprocess.run([worker,"--transfer-donor"],input=json.dumps(r),text=True,capture_output=True)
    assert p.returncode!=0 and not p.stdout


@pytest.mark.parametrize("change",["schema","bool_schema","extra","not_list","out_of_range","negative","bool_candidate",
                                   "duplicate","unordered","bool_donor","mismatched_donor","ambiguous_selection","unsupported_evidence"])
def test_response_rejection(change,monkeypatch):
    args=case_data("invalid_before");response={"schema_version":1,"candidate_indices":[1],"donor_index":1}
    if change=="schema":response["schema_version"]=0
    if change=="bool_schema":response["schema_version"]=True
    if change=="extra":response["extra"]=1
    if change=="not_list":response["candidate_indices"]={}
    if change=="out_of_range":response["candidate_indices"]=[9]
    if change=="negative":response["candidate_indices"]=[-1]
    if change=="bool_candidate":response["candidate_indices"]=[True]
    if change=="duplicate":response["candidate_indices"]=[1,1]
    if change=="unordered":args=case_data("duplicate_object");response["candidate_indices"]=[1,0]
    if change=="bool_donor":response["donor_index"]=True
    if change=="mismatched_donor":response["donor_index"]=None
    if change=="ambiguous_selection":args=case_data("duplicate_object");response["candidate_indices"]=[0,1]
    if change=="unsupported_evidence":response={"schema_version":1,"candidate_indices":[0],"donor_index":0}
    def corrupt(command,mode,r,timeout,*,decoder):return decoder(response)
    monkeypatch.setattr(transfer_donor,"_run",corrupt)
    with pytest.raises(ValueError):select(args,"rust","mock")


def test_compare_detects_missing_match_without_mutation(monkeypatch):
    args=case_data("base");before=deepcopy(asdict(args[0][0]))
    def corrupt(command,mode,r,timeout,*,decoder):return decoder({"schema_version":1,"candidate_indices":[],"donor_index":None})
    monkeypatch.setattr(transfer_donor,"_run",corrupt)
    with pytest.raises(ValueError,match="mismatch"):select(args,"compare","mock")
    assert asdict(args[0][0])==before


def test_python_default_and_native_failure(monkeypatch):
    args=case_data("base")
    def forbidden(*args,**kwargs):raise AssertionError("unexpected native execution")
    monkeypatch.setattr(transfer_donor,"_run",forbidden);assert select(args) is args[0][0]
    monkeypatch.undo()
    for backend,command in [("unknown",None),("rust","/nonexistent/worker")]:
        with pytest.raises(ValueError):select(args,backend,command)


def full_dataset(case="base"):
    d=OsmDataset()
    for n,(x,y) in {1:(10.,51.01),2:(10.,51.),10:(10.01,51.005),11:(10.,50.99)}.items():d.nodes[n]=OsmNode(n,x,y)
    d.ways[9]=OsmWay(9,[1,2],{"waterway":"canal","name":"Überleitung","wikidata":"QMAIN"})
    d.ways[100]=OsmWay(100,[1,10,2,11],{"waterway":"canal","name":"Zielkanal","wikidata":"QDONOR"})
    # Canal relations do not enter the separate parent-river proof/veto stage.
    d.relations[900]=OsmRelation(900,{"type":"waterway","waterway":"canal","name":"Speisekanal","wikidata":"QDONOR"},[{"type":"way","ref":100}])
    if case=="reversed":d.ways[100].node_ids.reverse()
    if case=="same_name":d.relations[900].tags["name"]="Überleitung"
    return d


@pytest.mark.parametrize("case",["base","reversed","same_name"])
def test_real_pbf_full_model(case,worker,osmium,tmp_path):
    d=full_dataset(case)
    pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"donor.pbf",osmium)
    loaded=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS)
    graph=fixtures.build_graph(loaded,"QMAIN");expected=fixtures.build_river_model(loaded,graph,"QMAIN")
    if case=="base":assert expected.source_donor.object_type=="relation" and expected.source_donor.osm_id==900
    for backend in ["rust","compare"]:
        actual=fixtures.build_river_model(loaded,graph,"QMAIN",donor_backend=backend,rust_command=worker)
        assert actual.as_dict()==expected.as_dict()


def test_full_model_without_python_donor_classifier(worker,monkeypatch):
    d=full_dataset();graph=fixtures.build_graph(d,"QMAIN");expected=fixtures.build_river_model(d,graph,"QMAIN")
    assert expected.source_donor.osm_id==900 and not expected.branches
    def forbidden(*args,**kwargs):raise AssertionError("Python donor classifier executed")
    monkeypatch.setattr(hydrology,"terminal_diversion_donor_python",forbidden)
    actual=fixtures.build_river_model(d,graph,"QMAIN",donor_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,donor_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("case",["no_command","record"])
def test_reference_cli_guard(case,tmp_path):
    path=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--donor-backend","rust"]
    if case=="record":args=["--record",str(path),"--donor-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],text=True,capture_output=True)
    assert p.returncode==2 and not path.exists()
