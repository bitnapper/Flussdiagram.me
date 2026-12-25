"""Retained direct/side branch, underground and feature composition parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import pytest
import native_test_api as hydrology
from native_test_api import build_graph
from flussdiagramme.osm import OsmNode,OsmWay,OsmRelation
from flussdiagramme.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference as frozen_reference
from test_direct_branches_rust import data as direct_data,CASES as DIRECT_CASES
from test_side_point_events_rust import side_data,TAGS
from test_canal_orientation_rust import data as canal_data,CASES as CANAL_CASES

@pytest.mark.parametrize('failure',['replace','missing_dataset','missing_model','schema','ordering','sum','minimum','collision','bad_state','missing_sides','missing_features'])
def test_errors_preserve_existing_handles(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(side_data(True).to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data','QTEST',save_as='prefix')
        s.dataset_model_features('data','prefix',save_as='features')
        s.dataset_model_connections('data','features',save_as='model')
        s.dataset_model_transfers('data','model',save_as='model')
        s.dataset_model_side_networks('data','model',save_as='sides')
        s.dataset_model_branches('data','sides',save_as='branches')
        before=s.get('branches',pointer='/branches')
        if failure=='replace':s.import_pbf('data',[source],osmium_command=osmium)
        model='features' if failure=='missing_sides' else 'sides'
        if failure=='missing_features':
            s.dataset_model_transfers('data','prefix',save_as='raw')
            s.dataset_model_side_networks('data','raw',save_as='raw');model='raw'
        if failure=='bad_state':s.put('bad',{'schema_version':1,'dataset_snapshot':s.get('sides',pointer='/dataset_snapshot')});model='bad'
        original=s.operation;captured=[]
        s.operation=lambda operation,**kwargs:captured.append(operation)
        s.dataset_model_branches('data',model,save_as='branches');s.operation=original
        operation=captured[0];configuration=operation['configuration']
        if failure=='missing_dataset':operation['key']='missing'
        if failure=='missing_model':operation['model_key']='missing'
        if failure=='collision':operation['save_as']='data'
        if failure=='schema':configuration['schema_version']=0
        if failure=='ordering':configuration['ordering']='wrong'
        if failure=='sum':configuration['sum_mode']='wrong'
        if failure=='minimum':configuration['minimum_km']=-1.
        with pytest.raises(ValueError):s.operation(operation)
        assert s.get('branches',pointer='/branches')==before


def test_direct_branch_keeps_relation_and_ignores_disconnected_way(worker):
    data = direct_data("relation_name")
    data.ways[300] = OsmWay(300, [12, 13], {"waterway": "stream"})
    data.relations[902] = OsmRelation(
        902, {"type": "waterway", "waterway": "stream", "name": "Unrelated"},
        [{"type": "way", "ref": 300}],
    )
    with RustWorkerSession(worker) as session:
        session.import_dataset("data", data)
        session.dataset_model_start("data", "Q1", save_as="model")
        for stage in ("features", "connections", "transfers", "side_networks", "branches"):
            getattr(session, "dataset_model_" + stage)("data", "model", save_as="model")
        branches = session.get("model", pointer="/branches")
        assert [(b["way_id"], b["relation_id"], b["label"]) for b in branches] == [
            (200, 901, "Named relation")
        ]
