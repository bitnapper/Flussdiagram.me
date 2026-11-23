"""Native directed endpoint and terminal assignment composition."""
from dataclasses import asdict
import json
import pytest
import native_test_api as hydrology
from native_test_api import build_graph
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_endpoint_connections_rust import case_data
from test_terminal_connections import dataset as terminal_data
from test_terminal_water_veto_rust import data as veto_data

@pytest.mark.parametrize('failure', ['replace', 'unknown_dataset', 'unknown_model', 'schema', 'collision', 'bad_state'])
def test_endpoint_composition_errors_preserve_previous_state(failure, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(terminal_data().to_overpass_json(), tmp_path / 'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data', [source], osmium_command=osmium)
        session.dataset_model_start('data', 'Q1', save_as='prefix')
        session.dataset_model_connections('data', 'prefix', save_as='connected')
        before = session.get('connected', pointer='/mouth_receiver')
        if failure == 'replace':
            session.import_pbf('data', [source], osmium_command=osmium)
        model = 'prefix'
        if failure == 'bad_state':
            snapshot = session.get('prefix', pointer='/dataset_snapshot')
            session.put('bad', {'schema_version': 1, 'dataset_snapshot': snapshot})
            model = 'bad'
        operation = {'op': 'dataset_model_connections', 'key': 'missing' if failure == 'unknown_dataset' else 'data', 'model_key': 'missing' if failure == 'unknown_model' else model, 'save_as': 'data' if failure == 'collision' else 'connected', 'configuration': {'schema_version': 76 if failure == 'schema' else 77, 'way_river_ids': []}}
        with pytest.raises(ValueError):
            session.operation(operation)
        assert session.get('connected', pointer='/mouth_receiver') == before
        assert session.stats()['retained_datasets'] == 1
