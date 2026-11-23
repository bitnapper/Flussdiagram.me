"""Bounded record export and removal of the CLI-owned full Python region."""
from copy import deepcopy
import json
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_connected_waterbodies_rust import data as water_data, CASES
from test_native_regional_driver import boundary, artifacts

def export(session, selection):
    result = OsmDataset()
    result.merge_json(session.dataset_records('region', **selection))
    return result

def test_record_order_tags_members_and_read_only_errors(worker):
    dataset, _ = water_data('relation')
    dataset.nodes[100] = OsmNode(100, 90, 80, {'name': 'Kätzchen', 'ele': '5'})
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        selected = {'node_ids': [100, 2, 1], 'way_ids': [20, 10], 'relation_ids': [30]}
        actual = export(session, selected)
        for name, key in [('nodes', 'node_ids'), ('ways', 'way_ids'), ('relations', 'relation_ids')]:
            assert list(getattr(actual, name)) == selected[key]
            assert getattr(actual, name) == {oid: getattr(dataset, name)[oid] for oid in selected[key]}
        for options in [{'node_ids': [999]}, {'way_ids': [20, 20]}, {'relation_ids': [999]}]:
            with pytest.raises(ValueError):
                session.dataset_records('region', **options)
        with pytest.raises(ValueError):
            session.dataset_publication_select('region', river_bounds=[[2, 0, 1, 1]])
        assert session.stats() == before

def test_far_geometry_pruned_and_explicit_nodes_preserved(worker):
    dataset, _ = water_data('nearby')
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        selected = session.dataset_publication_select('region', river_way_ids=[10], river_bounds=[[10, 50.9, 10.03, 51.01]], extra_node_ids=[4])
        assert 20 not in selected['way_ids']
        assert 4 in selected['node_ids']
        assert 10 in selected['way_ids']
