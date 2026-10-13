"""Exact overlap merge order, path identity and native evidence auditing."""
from copy import deepcopy
import json
import random
import subprocess
import sys
import pytest
from riverfahrplan import side_networks,side_groups
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def candidates(case):
    routes={"empty":[],"one":[[1,2]],"disjoint":[[1,2],[3,4]],"shared_port":[[1,2],[1,3]],
            "shared_inner":[[1,9,2],[3,9,4]],"reverse":[[1,2],[2,1]],"repeat_node":[[1,1,2],[2,2,3]],
            "empty_routes":[[],[],[1],[]],"bridge_two":[[1],[2],[1,2]],"bridge_three":[[1],[2],[3],[1,2,3]],
            "bridge_some":[[1],[2],[3],[4],[1,3]],"target_middle":[[9],[1],[2],[3],[1,2,3]],
            "chain":[[1,2],[3,4],[2,3],[4,5]],"equal_copies":[[1,2],[1,2]],"duplicate_object":[[1,2],[1,2]],
            "big_ids":[[-2**63,2**60],[2**60,2**63-1]],"set_collisions":[[0,8,16],[1,9,17],[2,10,18],[0,1,2]],
            "nonmonotonic":[[10],[8],[6],[4],[2],[10,6,2],[8,4,6]],"tuple_nodes":[(1,2),(2,3)]}[case]
    result=[{"nodes":nodes,"outlet":nodes[0] if nodes else None,"inlet":nodes[-1] if nodes else None,
             "length_m":float(i),"alternatives":[{"opaque":"preserve"}],"metadata":{"qa":["keep"],"river_id":"QKEEP"}} for i,nodes in enumerate(routes)]
    if case=="duplicate_object":result[1]=result[0]
    return result


def assert_identity(expected,actual):
    assert len(expected)==len(actual)
    for e,a in zip(expected,actual):
        assert e["nodes"]==a["nodes"] and list(e["nodes"])==list(a["nodes"])
        assert len(e["paths"])==len(a["paths"])
        assert all(x is y for x,y in zip(e["paths"],a["paths"]))


@pytest.mark.parametrize("case",["empty","one","disjoint","shared_port","shared_inner","reverse","repeat_node","empty_routes",
                                    "bridge_two","bridge_three","bridge_some","target_middle","chain","equal_copies","duplicate_object",
                                    "big_ids","set_collisions","nonmonotonic","tuple_nodes"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_group_contract(case,backend,worker):
    cs=candidates(case);before=deepcopy(cs);expected=side_networks._group_overlapping_paths(cs)
    actual=side_networks._group_overlapping_paths(cs,backend=backend,rust_command=worker)
    assert_identity(expected,actual);assert cs==before
    if case=="bridge_three":assert [next(i for i,c in enumerate(cs) if c is p) for p in actual[0]["paths"]]==[0,3,2,1]


@pytest.mark.parametrize("seed",range(10))
def test_generated_merge_histories(seed,worker):
    rng=random.Random(seed)
    for _ in range(20):
        cs=[{"nodes":[rng.randrange(-10,25)*8 for _ in range(rng.randrange(8))],"payload":i} for i in range(rng.randrange(35))]
        expected=side_networks._group_overlapping_paths(cs)
        actual=side_networks._group_overlapping_paths(cs,backend="compare",rust_command=worker)
        assert_identity(expected,actual)


def test_native_without_python_grouping_keeps_opaque_objects(worker,monkeypatch):
    cs=candidates("bridge_three");expected=side_networks._group_overlapping_paths(cs)
    def forbidden(*a,**k):raise AssertionError("Python overlap grouping executed")
    monkeypatch.setattr(side_networks,"_group_overlapping_paths_python",forbidden)
    actual=side_networks._group_overlapping_paths(cs,backend="rust",rust_command=worker)
    assert_identity(expected,actual)
    assert actual[0]["paths"][1]["metadata"] is cs[3]["metadata"]


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_real_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"groups.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid)
    expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,groups_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python overlap grouping executed")
    monkeypatch.setattr(side_networks,"_group_overlapping_paths_python",forbidden)
    actual=fixtures.build_river_model(d,g,rid,side_paths_backend="rust",topology_backend="rust",context_backend="rust",groups_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,groups_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


def request_capture(monkeypatch):
    requests=[]
    def capture(command,flag,r,t,**kwargs):requests.append(deepcopy(r));return None
    monkeypatch.setattr(side_groups,"_run",capture)
    side_networks._group_overlapping_paths(candidates("bridge_three"),backend="rust",rust_command="mock")
    return requests[0]


@pytest.mark.parametrize("change",["schema","extra","bool_id","float_id","null_id","string_id","oversized","not_list"])
def test_request_rejection(change,worker,monkeypatch):
    r=request_capture(monkeypatch)
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="bool_id":r["candidate_nodes"][0][0]=True
    if change=="float_id":r["candidate_nodes"][0][0]=1.0
    if change=="null_id":r["candidate_nodes"][0][0]=None
    if change=="string_id":r["candidate_nodes"][0][0]="1"
    if change=="oversized":r["candidate_nodes"][0][0]=2**63
    if change=="not_list":r["candidate_nodes"]={}
    p=subprocess.run([worker,"--side-groups"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout


@pytest.mark.parametrize("change",["schema","extra","steps_count","steps_type","extra_step","bool_target","wrong_target","missing_merge","reverse_merges",
                                    "duplicate_merge","bool_merge","groups_count","extra_group","wrong_path_order","bool_position","wrong_nodes","duplicate_node"])
def test_response_rejection(change,monkeypatch):
    cs=candidates("bridge_three")
    response={"schema_version":1,"steps":[{"target":None,"merged":[]} for _ in range(3)]+[{"target":0,"merged":[2,1]}],
              "groups":[{"candidate_indices":[0,3,2,1],"node_ids":[1,2,3]}]}
    if change=="schema":response["schema_version"]=True
    if change=="extra":response["extra"]=0
    if change=="steps_count":response["steps"].pop()
    if change=="steps_type":response["steps"]={}
    if change=="extra_step":response["steps"][0]["extra"]=0
    if change=="bool_target":response["steps"][-1]["target"]=False
    if change=="wrong_target":response["steps"][-1]["target"]=2
    if change=="missing_merge":response["steps"][-1]["merged"]=[2]
    if change=="reverse_merges":response["steps"][-1]["merged"]=[1,2]
    if change=="duplicate_merge":response["steps"][-1]["merged"]=[2,2,1]
    if change=="bool_merge":response["steps"][-1]["merged"]=[2,True]
    if change=="groups_count":response["groups"]=[]
    if change=="extra_group":response["groups"][0]["extra"]=0
    if change=="wrong_path_order":response["groups"][0]["candidate_indices"]=[0,3,1,2]
    if change=="bool_position":response["groups"][0]["candidate_indices"][0]=False
    if change=="wrong_nodes":response["groups"][0]["node_ids"]=[1,2,99]
    if change=="duplicate_node":response["groups"][0]["node_ids"]=[1,2,3,3]
    def corrupt(command,flag,r,t,*,decoder):return decoder(response)
    monkeypatch.setattr(side_groups,"_run",corrupt)
    with pytest.raises(ValueError):side_networks._group_overlapping_paths(cs,backend="rust",rust_command="mock")


def test_python_default_strict_failure_and_no_mutation(monkeypatch):
    cs=candidates("bridge_three");before=deepcopy(cs)
    def forbidden(*a,**k):raise AssertionError("native worker executed")
    monkeypatch.setattr(side_groups,"_run",forbidden)
    assert side_networks._group_overlapping_paths(cs)==side_networks._group_overlapping_paths_python(cs)
    monkeypatch.undo()
    for backend,command in [("unknown",None),("rust","/absent/worker")]:
        with pytest.raises(ValueError):side_networks._group_overlapping_paths(cs,backend=backend,rust_command=command)
    assert cs==before


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--groups-backend","rust"]
    if case=="record":args=["--record",str(out),"--groups-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()
