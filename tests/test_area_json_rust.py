"""File-based area enrichment matches Python without retransmitting the model."""
from copy import deepcopy
from contextlib import nullcontext
import json
from pathlib import Path
import pytest
from riverfahrplan import json_writer_rust as writer
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data
from riverfahrplan.areas import AreaIndex


def enrich(river, traversed=None, junctions=None):
    river.setdefault('metadata', {})['traversed_areas'] = traversed or []
    for branch, areas in zip(river.get('branches', []), junctions or [[]]*len(river.get('branches', []))):
        branch['junction_areas'] = areas
    return river


@pytest.mark.parametrize('identity', ['Q1', 'R20', 'W10'])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('session_mode', [False, True])
@pytest.mark.parametrize('shape', ['present', 'missing', 'duplicate'])
def test_ordered_patch_bytes(identity, backend, session_mode, shape, worker, tmp_path, monkeypatch):
    path = tmp_path/'river.json'
    original = {'wikidata_id': identity if identity.startswith('Q') else None,
                'name': 'Straße 🦖', 'main_path': [1, 2],
                'metadata': {'z': {'huge': 2**1000, 'tiny': 5e-324},
                             'traversed_areas': ['old'], 'a': [-0.0, 1e-5, 1e16]},
                'branches': [{'label': 'first', 'junction_areas': ['old'], 'end': -0.0},
                             {'label': 'second', 'nested': {'z': 1, 'a': 2}}], 'unknown': True}
    if identity.startswith(('R', 'W')): original['river_id'] = identity
    if shape == 'missing':
        original.pop('metadata'); original['branches'][0].pop('junction_areas')
    text = json.dumps(original, ensure_ascii=False, indent=2)
    if shape == 'duplicate': text = text.replace('"unknown": true', '"unknown": false, "unknown": true').replace('"huge":', '"dup": 1, "dup": 2, "huge":')
    path.write_text(text, encoding='utf-8')
    river = enrich(json.loads(text), [{'name': 'Zürich 🦦', 'osm_id': 2**100}],
                   [[{'match': 'boundary', 'z': -0.0, 'a': 1e-5}], []])
    expected = json.dumps(river, ensure_ascii=False, separators=(',', ':')).encode()
    original_run = writer._run; captured = []
    def measured(command, mode, request, timeout, **kwargs):
        captured.append(deepcopy(request)); assert mode == '--river-area-json'
        assert set(request) == {'schema_version', 'river_id', 'input_path', 'output_path', 'input_limit_bytes', 'areas_json'}
        assert set(json.loads(request['areas_json'])) == {'traversed_areas', 'junction_areas'}
        assert 'main_path' not in request and request['input_path'] != request['output_path']
        return original_run(command, mode, request, timeout, **kwargs)
    monkeypatch.setattr(writer, '_run', measured)
    with RustWorkerSession(worker) if session_mode else nullcontext(worker) as command:
        before = command.stats() if session_mode else None
        assert writer.write_area_json(river, path, backend=backend, rust_command=command) == path
        if session_mode: assert command.stats() == before
    assert path.read_bytes() == expected and len(captured) == 1
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('case', ['way', 'hole', 'admin', 'sort', 'boundary', 'missing_outer'])
def test_actual_area_queries_patch(case, worker, tmp_path):
    dataset = data(case); index = AreaIndex(dataset, backend='compare', rust_command=worker)
    path = tmp_path/'river.json'
    river = {'wikidata_id': 'Q1', 'main_path': [1, 2, 3],
             'branches': [{'junction_lon': 0.0, 'junction_lat': 0.0},
                          {'junction_lon': 1.0, 'junction_lat': 1.0}], 'metadata': {'keep': 'ok'}}
    path.write_text(json.dumps(river))
    enrich(river, index.intersect(river['main_path'], dataset.nodes),
           [index.containing_point(b['junction_lon'], b['junction_lat']) for b in river['branches']])
    writer.write_area_json(river, path, backend='compare', rust_command=worker)
    assert json.loads(path.read_text()) == river


@pytest.mark.parametrize('failure', ['schema', 'identity', 'input_limit', 'zero_limit', 'huge_limit', 'same_path',
                                    'missing', 'utf8', 'json', 'object', 'metadata', 'branches', 'branch', 'count',
                                    'areas_json', 'areas_type', 'junction_type', 'extra', 'patch_extra'])
def test_rejected_requests_preserve_input_and_session(failure, worker, tmp_path):
    path = tmp_path/'river.json'; output = tmp_path/'stage.json'; output.write_bytes(b'previous stage')
    river = {'wikidata_id': 'Q1', 'metadata': {}, 'branches': [{}]}
    request = {'schema_version': 98, 'river_id': 'Q1', 'input_path': str(path), 'output_path': str(output),
               'input_limit_bytes': 100000, 'areas_json': '{"traversed_areas":[],"junction_areas":[[]]}'}
    if failure == 'schema': request['schema_version'] = 97
    elif failure == 'identity': request['river_id'] = 'Q2'
    elif failure == 'input_limit': request['input_limit_bytes'] = 2
    elif failure == 'zero_limit': request['input_limit_bytes'] = 0
    elif failure == 'huge_limit': request['input_limit_bytes'] = 2**64-1
    elif failure == 'same_path': request['output_path'] = str(path)
    elif failure == 'missing': request['input_path'] = str(tmp_path/'missing')
    elif failure == 'metadata': river['metadata'] = None
    elif failure == 'branches': river['branches'] = None
    elif failure == 'branch': river['branches'] = [None]
    elif failure == 'count': river['branches'] = []
    elif failure == 'areas_json': request['areas_json'] = '{'
    elif failure == 'areas_type': request['areas_json'] = '{"traversed_areas":{},"junction_areas":[[]]}'
    elif failure == 'junction_type': request['areas_json'] = '{"traversed_areas":[],"junction_areas":[null]}'
    elif failure == 'extra': request['model'] = {}
    elif failure == 'patch_extra': request['areas_json'] = '{"traversed_areas":[],"junction_areas":[[]],"extra":null}'
    raw = b'\xff' if failure == 'utf8' else b'{' if failure == 'json' else b'[]' if failure == 'object' else json.dumps(river).encode()
    path.write_bytes(raw)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats()
        with pytest.raises(ValueError): session.run('--river-area-json', request, 300, decoder=lambda value: value)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert path.read_bytes() == raw and output.read_bytes() == b'previous stage'


@pytest.mark.parametrize('failure', ['extra', 'schema', 'bool', 'identity', 'path', 'length', 'zero', 'bytes_bool',
                                    'missing', 'utf8', 'json', 'object', 'wrong_river', 'compare'])
def test_invalid_ack_or_file_preserves_original(failure, worker, tmp_path, monkeypatch):
    path = tmp_path/'river.json'; path.write_bytes(b'{"wikidata_id":"Q1","name":"old"}')
    previous = path.read_bytes(); river = enrich(json.loads(previous)); run = writer._run
    def corrupt(command, mode, request, timeout, *, decoder):
        def decode(value):
            staged = Path(request['output_path'])
            if failure == 'extra': value['extra'] = None
            elif failure == 'schema': value['schema_version'] = 97
            elif failure == 'bool': value['schema_version'] = True
            elif failure == 'identity': value['river_id'] = 'Q2'
            elif failure == 'path': value['output_path'] = str(path)
            elif failure == 'length': value['bytes'] += 1
            elif failure == 'zero': value['bytes'] = 0
            elif failure == 'bytes_bool': value['bytes'] = True
            elif failure == 'missing': staged.unlink()
            else:
                payload = {'utf8': b'\xff', 'json': b'{', 'object': b'[]',
                           'wrong_river': b'{"wikidata_id":"Q2"}',
                           'compare': b'{"wikidata_id":"Q1","name":"changed"}'}[failure]
                staged.write_bytes(payload); value['bytes'] = len(payload)
            return decoder(value)
        return run(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(writer, '_run', corrupt)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError): writer.write_area_json(river, path, backend='compare', rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and not list(tmp_path.glob('.riverfahrplan-*'))


def test_output_limit_keeps_session_and_target(worker, tmp_path):
    path = tmp_path/'river.json'; path.write_bytes(b'{"wikidata_id":"Q1"}'); previous = path.read_bytes()
    river = enrich(json.loads(previous), ['x'*100000])
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        before = session.stats()
        with pytest.raises(ValueError, match='byte limit'): writer.write_area_json(river, path, backend='rust', rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and not list(tmp_path.glob('.riverfahrplan-*'))
