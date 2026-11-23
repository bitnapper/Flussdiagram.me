"""File-based area enrichment matches Python without retransmitting the model."""
from copy import deepcopy
from contextlib import nullcontext
import json
from pathlib import Path
import pytest
from riverfahrplan import json_writer_rust as writer
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data

def enrich(river, traversed=None, junctions=None):
    river.setdefault('metadata', {})['traversed_areas'] = traversed or []
    for branch, areas in zip(river.get('branches', []), junctions or [[]] * len(river.get('branches', []))):
        branch['junction_areas'] = areas
    return river

@pytest.mark.parametrize('failure', ['schema', 'identity', 'input_limit', 'zero_limit', 'huge_limit', 'same_path', 'missing', 'utf8', 'json', 'object', 'metadata', 'branches', 'branch', 'count', 'areas_json', 'areas_type', 'junction_type', 'extra', 'patch_extra'])
def test_rejected_requests_preserve_input_and_session(failure, worker, tmp_path):
    path = tmp_path / 'river.json'
    output = tmp_path / 'stage.json'
    output.write_bytes(b'previous stage')
    river = {'wikidata_id': 'Q1', 'metadata': {}, 'branches': [{}]}
    request = {'schema_version': 98, 'river_id': 'Q1', 'input_path': str(path), 'output_path': str(output), 'input_limit_bytes': 100000, 'areas_json': '{"traversed_areas":[],"junction_areas":[[]]}'}
    if failure == 'schema':
        request['schema_version'] = 97
    elif failure == 'identity':
        request['river_id'] = 'Q2'
    elif failure == 'input_limit':
        request['input_limit_bytes'] = 2
    elif failure == 'zero_limit':
        request['input_limit_bytes'] = 0
    elif failure == 'huge_limit':
        request['input_limit_bytes'] = 2 ** 64 - 1
    elif failure == 'same_path':
        request['output_path'] = str(path)
    elif failure == 'missing':
        request['input_path'] = str(tmp_path / 'missing')
    elif failure == 'metadata':
        river['metadata'] = None
    elif failure == 'branches':
        river['branches'] = None
    elif failure == 'branch':
        river['branches'] = [None]
    elif failure == 'count':
        river['branches'] = []
    elif failure == 'areas_json':
        request['areas_json'] = '{'
    elif failure == 'areas_type':
        request['areas_json'] = '{"traversed_areas":{},"junction_areas":[[]]}'
    elif failure == 'junction_type':
        request['areas_json'] = '{"traversed_areas":[],"junction_areas":[null]}'
    elif failure == 'extra':
        request['model'] = {}
    elif failure == 'patch_extra':
        request['areas_json'] = '{"traversed_areas":[],"junction_areas":[[]],"extra":null}'
    raw = b'\xff' if failure == 'utf8' else b'{' if failure == 'json' else b'[]' if failure == 'object' else json.dumps(river).encode()
    path.write_bytes(raw)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True})
        before = session.stats()
        with pytest.raises(ValueError):
            session.run('--river-area-json', request, 300, decoder=lambda value: value)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert path.read_bytes() == raw and output.read_bytes() == b'previous stage'

def test_output_limit_keeps_session_and_target(worker, tmp_path):
    path = tmp_path / 'river.json'
    path.write_bytes(b'{"wikidata_id":"Q1"}')
    previous = path.read_bytes()
    river = enrich(json.loads(previous), ['x' * 100000])
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        before = session.stats()
        with pytest.raises(ValueError, match='byte limit'):
            writer.write_area_json(river, path, backend='rust', rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and (not list(tmp_path.glob('.riverfahrplan-*')))
