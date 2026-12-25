"""Whole side-network composition from retained PBF and model handles."""
from dataclasses import asdict
import json
import pytest
from native_test_api import build_graph
from flussdiagramme.model import RiverBranch
from flussdiagramme.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from flussdiagramme.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_canal_orientation_rust import data as canal_data,CASES as CANAL_CASES
from test_side_paths_rust import graph_case

def topology_data(case):
    g,_=graph_case(case)
    d=OsmDataset()
    for n in set(g)|{1,2,3}:d.nodes[n]=OsmNode(n,10+n*0.00001,51+n*0.00002)
    d.ways[999999]=OsmWay(999999,[3,2,1],{'waterway':'river','name':'Main','wikidata':'QMAIN'})
    for a,b,attrs in g.edges(data=True):
        for wid in attrs['way_ids']:d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side'})
    return d


def test_no_side_candidates_preserves_graph(worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(
        topology_data("no_path").to_overpass_json(), tmp_path / "input.pbf", osmium
    )
    with RustWorkerSession(worker) as session:
        session.import_pbf("data", [source], osmium_command=osmium)
        session.dataset_model_start("data", "QMAIN", save_as="prefix")
        session.dataset_model_transfers("data", "prefix", save_as="transfers")
        session.dataset_model_side_networks("data", "transfers", save_as="sides")

        assert session.get("sides", pointer="/side_network_branches") == []
        assert session.get("sides", pointer="/side_stream_way_ids") == []
        assert session.get("sides", pointer="/unresolved_side_stream_components") == []
        graph = session.get("sides", pointer="/side_network_graph")
        assert graph["node_order"] == [1, 10, 11, 2]
        assert [(edge["a"], edge["b"]) for edge in graph["edges"]] == [(1, 10), (11, 2)]


@pytest.mark.parametrize('failure',['replace','missing_dataset','missing_model','schema','ordering','sum','collision','bad_state','missing_transfers'])
def test_errors_preserve_existing_handles(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(canal_data('correct').to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data','Q2',save_as='prefix')
        s.dataset_model_transfers('data','prefix',save_as='transfers')
        s.dataset_model_side_networks('data','transfers',save_as='sides')
        before=s.get('sides',pointer='/side_network_branches')
        if failure=='replace':s.import_pbf('data',[source],osmium_command=osmium)
        model='prefix' if failure=='missing_transfers' else 'transfers'
        if failure=='bad_state':s.put('bad',{'schema_version':1,'dataset_snapshot':s.get('transfers',pointer='/dataset_snapshot')});model='bad'
        operation={'op':'dataset_model_side_networks','key':'missing' if failure=='missing_dataset' else 'data',
            'model_key':'missing' if failure=='missing_model' else model,'save_as':'data' if failure=='collision' else 'sides',
            'configuration':{'schema_version':0 if failure=='schema' else 79,
                'ordering':'wrong' if failure=='ordering' else 'cpython_64_networkx_filtered_v1','sum_mode':'wrong' if failure=='sum' else 'plain'}}
        with pytest.raises(ValueError):s.operation(operation)
        assert s.get('sides',pointer='/side_network_branches')==before


def test_two_reversed_canals_keep_independent_main_edges(worker):
    data = canal_data("reverse")
    data.nodes[8] = OsmNode(8, 10.01, 50.99)
    tags = {"waterway": "canal", "name": "Second", "wikidata": "Q3"}
    data.ways[40] = OsmWay(40, [8, 1], tags)
    data.ways[41] = OsmWay(41, [8, 3], tags)
    data.relations[300] = OsmRelation(
        300, {"type": "waterway", **tags},
        [{"type": "way", "ref": wid, "role": ""} for wid in (40, 41)],
    )
    with RustWorkerSession(worker) as session:
        session.import_dataset("data", data)
        session.dataset_model_start("data", "Q2", save_as="prefix")
        session.dataset_model_transfers("data", "prefix", save_as="transfers")
        original = session.get("transfers", pointer="/graph")
        session.dataset_model_side_networks("data", "transfers", save_as="sides")
        diagnostics = session.get("sides", pointer="/unresolved_side_stream_components")
        assert {(d["canal_id"], d["way_id"]) for d in diagnostics
                if d["reason"] == "reversed_canal_way"} == {("Q1", 10), ("Q3", 40)}
        assert session.get("transfers", pointer="/graph") == original
