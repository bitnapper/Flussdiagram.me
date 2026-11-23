"""One bounded file bridge preserves selection, record order and cleanup."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmDataset, OsmNode
from test_graph_rust import worker, osmium, pbf_fixtures
from test_connected_waterbodies_rust import data, CASES
from test_native_publication_files import file
from test_compact_python_region import export

def test_late_native_error_removes_partial_export(worker, tmp_path):
    dataset, _ = data('base')
    dataset.ways[10].tags['large'] = 'x' * 10000
    output = tmp_path / 'partial.jsonl'
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        packet = {'op': 'dataset_publication_file', 'schema_version': 108, 'key': 'region', 'request': {'schema_version': 108, 'files': [], 'river_way_ids': [10], 'river_bounds': [], 'input_limit_bytes': 65536, 'record_limit_bytes': 2048, 'output_path': str(output)}}
        with pytest.raises(ValueError, match='record byte limit'):
            session.operation(packet)
        assert session.stats() == before and (not output.exists())

@pytest.mark.parametrize('failure', ['outer', 'inner', 'key', 'missing', 'identity', 'input_limit', 'record_limit', 'zero_limit', 'extra', 'existing', 'parent', 'tag_order'])
def test_native_failures_preserve_source_and_existing_files(failure, worker, tmp_path):
    dataset, _ = data('base')
    files = [file(tmp_path, 'Q1', [1, 2])]
    out = tmp_path / 'output.jsonl'
    request = {'schema_version': 108, 'files': files, 'river_way_ids': [], 'river_bounds': [], 'input_limit_bytes': 65536, 'record_limit_bytes': 65536, 'output_path': str(out), 'preserve_tag_order': False}
    packet = {'op': 'dataset_publication_file', 'key': 'region', 'schema_version': 108, 'request': request}
    if failure == 'outer':
        packet['schema_version'] = 107
    elif failure == 'inner':
        request['schema_version'] = 107
    elif failure == 'key':
        packet['key'] = 'caller'
    elif failure == 'missing':
        files[0]['input_path'] = str(tmp_path / 'missing')
    elif failure == 'identity':
        files[0]['river_id'] = 'Q2'
    elif failure == 'input_limit':
        request['input_limit_bytes'] = 2
    elif failure == 'record_limit':
        request['record_limit_bytes'] = 2
    elif failure == 'zero_limit':
        request['record_limit_bytes'] = 0
    elif failure == 'extra':
        request['extra'] = None
    elif failure == 'existing':
        out.write_bytes(b'keep')
    elif failure == 'parent':
        request['output_path'] = str(tmp_path / 'missing' / 'output.jsonl')
    elif failure == 'tag_order':
        request['preserve_tag_order'] = True
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        session.put('caller', {'keep': True})
        before = session.stats()
        with pytest.raises(ValueError):
            session.operation(packet)
        assert session.stats() == before and session.get('caller') == {'keep': True}
        assert session.dataset_publication_select('region', extra_node_ids=[1])['node_ids']
    if failure == 'existing':
        assert out.read_bytes() == b'keep'
    else:
        assert not out.exists()
