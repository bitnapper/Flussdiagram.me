"""Native branch kinds, side geometry and directed connection roles."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
import pytest
from riverfahrplan import hydrology,side_networks,branch_topology
from riverfahrplan.osm import OsmDataset,OsmNode
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


@pytest.mark.parametrize("route",[[],[1],[9],[9,1],[1,9],[9,1,8],[9,8,1,7],[1,9,2],[2,9,1],[1,9,2,8,3],
                                  [9,1,9,1],[1,1,9],[9,1,1],[3,9,1,8,2,3],[9,1,8,7,6],[9,8,7,1,6],[2**60,1,2]])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_classification_and_connections(route,backend,worker):
    main={1,2,3};index={1:2,2:1,3:0};distances={1:2000.,2:1000.,3:0.}
    before=deepcopy((route,main,index,distances))
    assert hydrology.classify_branch(route,main,index,backend=backend,rust_command=worker)==hydrology.classify_branch(route,main,index)
    assert side_networks.directed_side_stream_connections(route,main,distances,backend=backend,rust_command=worker)==side_networks.directed_side_stream_connections(route,main,distances)
    assert (route,main,index,distances)==before


@pytest.mark.parametrize("distance",[{1:0.,2:0.},{1:1.,2:1.},{1:-1000.,2:-2000.},{1:1e308,2:1e-308}])
def test_connection_distance_order(distance,worker):
    side_networks.directed_side_stream_connections([1,9,2],{1,2},distance,backend="compare",rust_command=worker)


def geometry(case):
    d=OsmDataset()
    for n,(x,y) in {1:(0.,0.),2:(0.,1.),3:(0.,2.),4:(1.,1.),5:(-1.,1.)}.items():d.nodes[n]=OsmNode(n,x,y)
    path=[1,2,3];junction=2;route=[4,2,5];main=set(path)
    if case=="first":junction=1;route=[1,4]
    if case=="last":junction=3;route=[3,4]
    if case=="no_contact":route=[4,5]
    if case=="main_neighbors":route=[1,2,3]
    if case=="missing_outer":del d.nodes[4]
    if case=="previous_priority":route=[5,2,4]
    if case=="next_after_main":route=[1,2,4]
    if case=="repeat_route":route=[1,2,3,2,4]
    if case=="repeat_path":path=[1,2,3,2,1]
    if case=="singleton":path=[2];main={2}
    if case=="collinear":d.nodes[4].lon=0.
    if case=="huge_finite":d.nodes[1].lon=-1e308;d.nodes[3].lon=1e308;d.nodes[4].lon=1e308;d.nodes[4].lat=1e308
    return d,path,junction,route,main


@pytest.mark.parametrize("case",["base","first","last","no_contact","main_neighbors","missing_outer","previous_priority",
                                    "next_after_main","repeat_route","repeat_path","singleton","collinear","huge_finite"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_side_geometry(case,backend,worker):
    args=geometry(case);before=deepcopy((args[0].to_overpass_json(),args[1:]))
    assert side_networks.branch_side(*args,backend=backend,rust_command=worker)==side_networks.branch_side(*args)
    assert (args[0].to_overpass_json(),args[1:])==before


def test_random_and_threshold_geometry(worker):
    rng=random.Random(29)
    for _ in range(150):
        d,path,junction,route,main=geometry("base")
        for n in d.nodes.values():n.lon=rng.uniform(-180,180);n.lat=rng.uniform(-90,90)
        side_networks.branch_side(d,path,junction,route,main,backend="compare",rust_command=worker)
        nodes=[rng.randrange(8) for _ in range(rng.randrange(20))];distances={1:1.,2:2.,3:3.}
        hydrology.classify_branch(nodes,main,{1:2,2:1,3:0},backend="compare",rust_command=worker)
        side_networks.directed_side_stream_connections(nodes,main,distances,backend="compare",rust_command=worker)
    for delta in [math.nextafter(1e-15,-math.inf),1e-15,math.nextafter(1e-15,math.inf),-1e-15]:
        d,path,junction,route,main=geometry("base");d.nodes[3].lat=1.;d.nodes[1].lat=0.;d.nodes[2].lat=0.;d.nodes[4].lon=delta
        side_networks.branch_side(d,path,junction,route,main,backend="compare",rust_command=worker)


def test_native_primitives_block_python(worker,monkeypatch):
    args=geometry("base");e=side_networks.branch_side(*args)
    def forbidden(*a,**k):raise AssertionError("Python branch primitive executed")
    monkeypatch.setattr(hydrology,"classify_branch_python",forbidden)
    monkeypatch.setattr(side_networks,"branch_side_python",forbidden)
    monkeypatch.setattr(side_networks,"directed_side_stream_connections_python",forbidden)
    assert hydrology.classify_branch([1,9,2],{1,2},{1:1,2:0},backend="rust",rust_command=worker)==("side_stream",2,1)
    assert side_networks.branch_side(*args,backend="rust",rust_command=worker)==e
    assert side_networks.directed_side_stream_connections([1,9,2],{1,2},{1:0.,2:1000.},backend="rust",rust_command=worker)==[{"node_id":1,"km":0.,"role":"outlet"},{"node_id":2,"km":1.,"role":"inlet"}]


@pytest.mark.parametrize("rid",["Q1","Q2"])
def test_full_pbf_models(rid,worker,osmium,tmp_path,monkeypatch):
    d=full_dataset();pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"topology.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS);g=fixtures.build_graph(d,rid);expected=fixtures.build_river_model(d,g,rid)
    assert fixtures.build_river_model(d,g,rid,context_backend="compare",side_paths_backend="compare",topology_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python branch primitive executed")
    monkeypatch.setattr(hydrology,"classify_branch_python",forbidden)
    monkeypatch.setattr(side_networks,"branch_side_python",forbidden)
    monkeypatch.setattr(side_networks,"directed_side_stream_connections_python",forbidden)
    assert fixtures.build_river_model(d,g,rid,context_backend="rust",side_paths_backend="rust",topology_backend="rust",rust_command=worker).as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,context_backend=backend,side_paths_backend=backend,topology_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]


@pytest.mark.parametrize("change",["schema","extra","boolean_kind","wrong_kind","bool_junction","unknown_junction","wrong_rejoin","missing_rejoin","wrong_side","wrong_connection"])
def test_response_rejection(change,monkeypatch):
    mode="side" if change=="wrong_side" else "connections" if change=="wrong_connection" else "classify"
    result=["side_stream",1,2]
    if change=="boolean_kind":result[0]=True
    if change=="wrong_kind":result[0]="unknown"
    if change=="bool_junction":result[1]=True
    if change=="unknown_junction":result[1]=99
    if change=="wrong_rejoin":result[2]=99
    if change=="missing_rejoin":result[2]=None
    if change=="wrong_side":result="up"
    if change=="wrong_connection":result=[{"node_id":1,"km":0.,"role":"outlet"}]
    response={"schema_version":1,"result":result}
    if change=="schema":response["schema_version"]=True
    if change=="extra":response["extra"]=0
    def corrupt(command,flag,r,t,*,decoder):return decoder(response)
    monkeypatch.setattr(branch_topology,"_run",corrupt)
    with pytest.raises(ValueError):branch_topology.select(mode,[1,9,2],{1,2},main_index={1:0,2:1},distances={1:0.,2:1.},backend="rust",rust_command="mock",reference=lambda:None)


@pytest.mark.parametrize("case",["no_command","record"])
def test_cli_guards(case,tmp_path):
    out=tmp_path/"ref.json";args=["--check",str(fixtures.ROOT/"tests/fixtures/graph_reference.json"),"--topology-backend","rust"]
    if case=="record":args=["--record",str(out),"--topology-backend","compare","--rust-command","unused"]
    p=subprocess.run([sys.executable,str(fixtures.ROOT/"scripts/check-graph-reference.py"),*args],capture_output=True,text=True)
    assert p.returncode==2 and not out.exists()


@pytest.mark.parametrize("change",["schema","extra","mode","bool_id","duplicate_main","duplicate_index","missing_index","duplicate_distance","missing_distance","duplicate_coordinate"])
def test_request_rejection(change,worker,monkeypatch):
    requests=[]
    def capture(command,flag,r,t,**kwargs):requests.append(deepcopy(r));return None
    monkeypatch.setattr(branch_topology,"_run",capture)
    hydrology.classify_branch([1,9,2],{1,2},{1:0,2:1},backend="rust",rust_command="mock")
    r=requests[0]
    if change=="schema":r["schema_version"]=0
    if change=="extra":r["extra"]=0
    if change=="mode":r["mode"]="unknown"
    if change=="bool_id":r["node_ids"][0]=True
    if change=="duplicate_main":r["main_nodes"].append(1)
    if change=="duplicate_index":r["main_index"].append(r["main_index"][0])
    if change=="missing_index":r["main_index"]=[]
    if change in {"duplicate_distance","missing_distance"}:
        r["mode"]="connections";r["distances"]=[{"node":1,"distance_m":0.},{"node":2,"distance_m":1.}]
        if change=="duplicate_distance":r["distances"].append(r["distances"][0])
        else:r["distances"].pop()
    if change=="duplicate_coordinate":
        r["mode"]="side";r["junction"]=1;r["path"]=[1,2];r["nodes"]=[{"id":1,"lon":0.,"lat":0.}]*2
    p=subprocess.run([worker,"--branch-topology"],input=json.dumps(r),capture_output=True,text=True)
    assert p.returncode!=0 and not p.stdout


def test_python_default_and_native_failures(monkeypatch):
    def forbidden(*a,**k):raise AssertionError("native worker executed")
    monkeypatch.setattr(branch_topology,"_run",forbidden)
    assert hydrology.classify_branch([1],{1},{1:0})==("tributary",1,None)
    monkeypatch.undo()
    for backend,command in [("unknown",None),("rust","/absent/worker")]:
        with pytest.raises(ValueError):hydrology.classify_branch([1],{1},{1:0},backend=backend,rust_command=command)


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
def test_frozen_native_without_any_python_primitive(name,filename,rid,old,worker,monkeypatch):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    expected=reference.snapshot(d,rid)
    def forbidden(*a,**k):raise AssertionError("Python branch primitive executed")
    monkeypatch.setattr(hydrology,"classify_branch_python",forbidden)
    monkeypatch.setattr(side_networks,"branch_side_python",forbidden)
    monkeypatch.setattr(side_networks,"directed_side_stream_connections_python",forbidden)
    actual=reference.snapshot(d,rid,context_backend="rust",side_paths_backend="rust",topology_backend="rust",rust_command=worker)
    assert reference.differences(expected,actual)==[]


def test_compare_detects_missing_classification(monkeypatch):
    def corrupt(command,flag,r,t,*,decoder):return decoder({"schema_version":1,"result":None})
    monkeypatch.setattr(branch_topology,"_run",corrupt)
    with pytest.raises(ValueError,match="mismatch"):
        hydrology.classify_branch([1,9,2],{1,2},{1:0,2:1},backend="compare",rust_command="mock")
