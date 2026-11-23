"""Full neutral RiverModel parity from retained PBF through finalization."""
import json
import pytest
import native_test_api as hydrology
from native_test_api import build_graph
from riverfahrplan.model import RiverModel
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_canal_orientation_rust import data as canal_data, CASES as CANAL_CASES
from test_direct_branches_rust import data as direct_data, CASES as DIRECT_CASES
from test_side_point_events_rust import side_data
from test_transfer_donor_rust import full_dataset
from test_graph_hydrology import _source_formation_data

@pytest.mark.parametrize('failure', ['replace', 'missing_dataset', 'missing_model', 'schema', 'collision', 'bad_state', 'missing_branches', 'identities', 'duplicate_identity', 'casefold', 'bad_point', 'bad_connections'])
def test_errors_preserve_existing_model(failure, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(side_data(True).to_overpass_json(), tmp_path / 'input.pbf', osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data', [source], osmium_command=osmium)
        s.dataset_model_start('data', 'QTEST', save_as='prefix')
        for stage in ['features', 'connections', 'transfers', 'side_networks']:
            getattr(s, 'dataset_model_' + stage)('data', 'prefix', save_as='prefix')
        s.dataset_model_branches('data', 'prefix', save_as='branches')
        s.dataset_model_finalize('data', 'branches', save_as='final')
        before = s.get('final', pointer='/model')
        if failure == 'replace':
            s.import_pbf('data', [source], osmium_command=osmium)
        model = 'prefix' if failure == 'missing_branches' else 'branches'
        if failure == 'bad_state':
            s.put('bad', {'schema_version': 1, 'dataset_snapshot': s.get('branches', pointer='/dataset_snapshot')})
            model = 'bad'
        if failure in {'bad_point', 'bad_connections'}:
            state = s.get('branches')
            if failure == 'bad_point':
                state['events'][0].pop('node_id')
            else:
                state['branches'][0]['connections'] = None
            s.put('bad', state)
            model = 'bad'
        original = s.operation
        captured = []
        s.operation = lambda operation, **kwargs: captured.append(operation)
        s.dataset_model_finalize('data', model, save_as='final')
        s.operation = original
        operation = captured[0]
        config = operation['configuration']
        if failure == 'missing_dataset':
            operation['key'] = 'missing'
        if failure == 'missing_model':
            operation['model_key'] = 'missing'
        if failure == 'collision':
            operation['save_as'] = 'data'
        if failure == 'schema':
            config['schema_version'] = 0
        if failure == 'identities':
            config['way_river_ids'] = [{'way_id': True, 'river_id': 'W1'}]
        if failure == 'duplicate_identity':
            config['way_river_ids'] = [{'way_id': 204, 'river_id': 'W1'}] * 2
        if failure == 'casefold':
            config['casefold'] = {'ab': 'x'}
        with pytest.raises(ValueError):
            s.operation(operation)
        assert s.get('final', pointer='/model') == before
