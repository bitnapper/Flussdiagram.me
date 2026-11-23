"""Transfers composed inside the retained worker without Python graph preparation."""
from dataclasses import asdict
import json
import pytest
from native_test_api import build_graph
from riverfahrplan.model import RiverBranch
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_transfers_rust import data
CASES = ['base', 'reverse', 'missing_inner', 'duplicate_nodes', 'duplicate_members', 'no_name', 'same_name', 'empty_tags', 'destination_fill', 'destination_different', 'external_way_only', 'pressure_external', 'pressure_transfer', 'wrong_relation_type', 'waterway_key_only', 'returning', 'through_contact', 'cycle', 'competing_external', 'external_target_rank', 'two_components', 'tied_routes', 'tied_routes_reversed_members', 'bulk_exclusion', 'name_fallback_collision']

@pytest.mark.parametrize('failure', ['replace', 'missing_model', 'schema', 'ordering', 'collision', 'bad_state'])
def test_held_transfers_preserve_state_on_error(failure, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path / 'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data', [source], osmium_command=osmium)
        session.dataset_model_start('data', 'QSOURCE', save_as='prefix')
        session.dataset_model_transfers('data', 'prefix', save_as='transfers')
        before = session.get('transfers', pointer='/transfer_branches')
        if failure == 'replace':
            session.import_pbf('data', [source], osmium_command=osmium)
        model = 'prefix'
        if failure == 'bad_state':
            session.put('bad', {'schema_version': 1, 'dataset_snapshot': session.get('prefix', pointer='/dataset_snapshot')})
            model = 'bad'
        operation = {'op': 'dataset_model_transfers', 'key': 'data', 'model_key': 'missing' if failure == 'missing_model' else model, 'save_as': 'data' if failure == 'collision' else 'transfers', 'configuration': {'schema_version': 0 if failure == 'schema' else 78, 'ordering': 'wrong' if failure == 'ordering' else 'cpython_64_networkx_filtered_v1', 'sum_mode': 'plain'}}
        with pytest.raises(ValueError):
            session.operation(operation)
        assert session.get('transfers', pointer='/transfer_branches') == before
