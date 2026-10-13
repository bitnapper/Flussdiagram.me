"""Native standing-area veto inside the native terminal-parent proof."""
import json
import pytest
from riverfahrplan import terminal_connections,sources
from riverfahrplan.osm import OsmNode,OsmWay,OsmRelation
from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.water_features import waterway_relation_index
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case):
    d=full_dataset()
    for n,(x,y) in {1001:(9.998,50.998),1002:(10.002,50.998),1003:(10.002,51.002),1004:(9.998,51.002)}.items():d.nodes[n]=OsmNode(n,x,y)
    d.ways[50]=OsmWay(50,[1001,1002,1003,1004,1001],{"natural":"water","water":"lake","name":"Lake"})
    if case=="none":del d.ways[50]
    if case=="flowing_area":d.ways[50].tags["water"]="river"
    if case=="missing_ring":del d.nodes[1001]
    if case=="boundary":d.nodes[1001].lat=51.;d.nodes[1002].lat=51.
    if case=="incomplete_parent":d.ways[20].node_ids=[1,6,3,5]
    if case=="multiple_parents":
        d.ways[21]=OsmWay(21,[4,1,6,3,5],{"waterway":"river","wikidata":"Q3"})
        d.relations[201]=OsmRelation(201,{"type":"waterway","waterway":"river","wikidata":"Q3"},[{"type":"way","ref":21}])
    return d


@pytest.mark.parametrize("case",["none","base","flowing_area","missing_ring","boundary","incomplete_parent","multiple_parents"])
@pytest.mark.parametrize("backend",["rust","compare"])
def test_parent_veto_contract(case,backend,worker):
    d=data(case);result=build_graph(d,"Q1");main,_,path=select_main_path(result);index=waterway_relation_index(d)
    expected=terminal_connections.returning_waterway_context(d,result,main,path,index)
    actual=terminal_connections.returning_waterway_context(d,result,main,path,index,backend=backend,waterbodies_backend=backend,rust_command=worker)
    assert actual==expected
    if case in {"base","boundary","incomplete_parent","multiple_parents"}:assert actual==(None,[])


def test_native_proof_and_geometry_without_python_algorithms(worker,monkeypatch):
    d=data("multiple_parents");result=build_graph(d,"Q1");main,_,path=select_main_path(result);index=waterway_relation_index(d)
    def forbidden(*a,**k):raise AssertionError("Python terminal proof or standing geometry executed")
    monkeypatch.setattr(terminal_connections,"_returning_waterway_context_python",forbidden)
    monkeypatch.setattr(sources,"find_mouth_waterbody_python",forbidden)
    assert terminal_connections.returning_waterway_context(d,result,main,path,index,backend="rust",waterbodies_backend="rust",rust_command=worker)==(None,[])


@pytest.mark.parametrize("case",["base","none","incomplete_parent"])
def test_full_models(case,worker,monkeypatch):
    d=data(case);g=build_graph(d,"Q1");expected=fixtures.build_river_model(d,g,"Q1")
    assert fixtures.build_river_model(d,g,"Q1",stem_backend="compare",waterbodies_backend="compare",rust_command=worker).as_dict()==expected.as_dict()
    def forbidden(*a,**k):raise AssertionError("Python standing-area geometry executed")
    monkeypatch.setattr(sources,"find_mouth_waterbody_python",forbidden)
    actual=fixtures.build_river_model(d,g,"Q1",stem_backend="rust",waterbodies_backend="rust",rust_command=worker)
    assert actual.as_dict()==expected.as_dict()


@pytest.mark.parametrize("name,filename,rid,old",reference.CASES)
@pytest.mark.parametrize("backend",["rust","compare"])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=="equal_paths":del d.ways[13]
    frozen=json.loads((fixtures.ROOT/"tests/fixtures/graph_reference.json").read_text())
    actual=reference.snapshot(d,rid,stem_backend=backend,waterbodies_backend=backend,rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"],actual)==[]
