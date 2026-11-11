"""Exact native graph lengths and strict C-runtime failure semantics."""
from copy import deepcopy
import math
import random
import pytest

from native_pbf_helpers import read_pbf_graph_rust
from riverfahrplan import graph_rust
from riverfahrplan.graph import GEOD,build_graph,GraphResult
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def dataset(seed=31,count=300):
    rng=random.Random(seed);d=OsmDataset()
    for i in range(count):
        a,b=2*i,2*i+1;lon,lat=rng.uniform(-180,180),rng.uniform(-89,89)
        x,y,_=GEOD.fwd(lon,lat,rng.uniform(-180,180),rng.choice([149.999999999,150.,150.000000001,1e3,1e6]))
        d.nodes[a]=OsmNode(a,lon,lat);d.nodes[b]=OsmNode(b,x,y);d.ways[i]=OsmWay(i,[a,b],{"waterway":"stream","wikidata":"QTEST"})
    return d


@pytest.mark.parametrize("seed",[31,34,91])
def test_exact_inverse_weights(seed,worker):
    d=dataset(seed);before=deepcopy(d.to_overpass_json());expected=build_graph(d,"QTEST")
    for backend in ["rust","compare"]:
        actual=build_graph(d,"QTEST",backend=backend,rust_command=worker)
        graph_rust.assert_graph_equivalent(expected,actual)
        assert all(expected.graph[a][b]["length_m"]==actual.graph[a][b]["length_m"] for a,b in expected.graph.edges)
    assert d.to_overpass_json()==before


def test_exact_inverse_on_encoded_pbf(worker,osmium,tmp_path):
    d=dataset(count=80);pbf=fixtures.pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/"geod.pbf",osmium)
    d=fixtures.load_pbf_dataset(pbf,osmium,fixtures.REGIONAL_FILTER_EXPRESSIONS)
    expected=build_graph(d,"QTEST");actual=read_pbf_graph_rust([pbf],"QTEST",command=worker,osmium_command=osmium)
    graph_rust.assert_graph_equivalent(expected,actual)
    assert all(expected.graph[a][b]["length_m"]==actual.graph[a][b]["length_m"] for a,b in expected.graph.edges)


@pytest.mark.parametrize("failure",["missing_library","wrong_version"])
def test_no_hidden_inverse_fallback(failure,worker,monkeypatch):
    contract=graph_rust.geodesic_runtime_contract()
    if failure=="missing_library":contract["library"]="/absent/proj"
    else:contract["version"]="wrong"
    monkeypatch.setattr(graph_rust,"geodesic_runtime_contract",lambda:contract)
    with pytest.raises(ValueError):build_graph(dataset(count=2),"QTEST",backend="rust",rust_command=worker)


def test_one_ulp_weight_difference_is_rejected():
    d=dataset(count=2);a=build_graph(d,"QTEST");b=GraphResult(a.graph.copy(),a.directed_votes.copy(),a.main_way_ids.copy(),a.main_edge_keys.copy())
    u,v=next(iter(b.graph.edges));b.graph[u][v]["length_m"]=math.nextafter(b.graph[u][v]["length_m"],math.inf)
    with pytest.raises(ValueError,match="edge"):graph_rust.assert_graph_equivalent(a,b)


def test_graph_does_not_call_python_inverse(worker,monkeypatch):
    d=dataset(count=30);expected=build_graph(d,"QTEST")
    def forbidden(*a,**k):raise AssertionError("Python inverse executed")
    monkeypatch.setattr(GEOD,"inv",forbidden)
    actual=build_graph(d,"QTEST",backend="rust",rust_command=worker)
    graph_rust.assert_graph_equivalent(expected,actual)
