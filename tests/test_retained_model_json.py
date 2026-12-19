"""Ordered retained RiverModel files preserve publication metadata and byte spelling."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from flussdiagramme import json_writer_rust as writer
from flussdiagramme.model import RiverModel
from flussdiagramme.worker_session import RustWorkerSession
from flussdiagramme.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_native_regional_batch import prepare, job
from test_retained_model_geojson import retained

@pytest.mark.parametrize('identity', ['Q1', 'R20', 'W10'])
def test_defaults_metadata_order_duplicate_keys_and_float_spelling(identity, worker, tmp_path, monkeypatch):
    raw = {'wikidata_id': identity, 'name': 'Straße 🦦', 'mouth_node_id': 1, 'source_node_id': 2,
           'main_length_km': -0.0, 'main_path': [2, 1], 'branches': [
               {'way_id': 10, 'kind': 'tributary', 'label': None, 'junction_node_id': 1, 'junction_km': 0.0}],
           'events': [{'node_id': 1, 'km': 0.0, 'kind': 'weir', 'label': 'Test'}]}
    model = RiverModel.from_dict(raw)
    model.metadata = {'z': {7: 'integer', '7': 'text', None: 'null', 'null': 'string'},
                      'a': [2**1000, -2**1000, -0.0, 1e-5, 1e16, 5e-324], 'end': ('ß', True, None)}
    expected = json.dumps(model.as_dict(), ensure_ascii=False, separators=(',', ':')).encode()
    stored = retained(model); stored['model'] = raw
    with RustWorkerSession(worker) as session:
        session.put('held', stored); before = session.stats()
        def forbidden(): raise AssertionError('complete Python model serialized')
        monkeypatch.setattr(model, 'as_dict', forbidden)
        path = writer.write_model_json(model, tmp_path/'river.json', backend='rust', rust_command=session,
                                       retained_model_key='held')
        assert path.read_bytes() == expected and session.stats() == before
    assert b'"7":"integer","7":"text"' in expected

@pytest.mark.parametrize('failure', ['schema', 'inner_schema', 'owner', 'key', 'foreign', 'json', 'metadata_type',
                                    'missing_path', 'extra', 'model_field'])
def test_bad_requests_never_write_or_change_owners(failure, worker, tmp_path):
    model = RiverModel('Q1', 'Test', 1, 2, 4.0, [2, 1]); target = tmp_path/'model.json'
    request = dict(schema_version=97, metadata_json='{}', output_path=str(target))
    op = dict(op='model_json_file', schema_version=97, key='held', river_id='Q1', request=request)
    stored = retained(model)
    if failure == 'schema': op['schema_version'] = 96
    elif failure == 'inner_schema': request['schema_version'] = 96
    elif failure == 'owner': op['river_id'] = 'OTHER'
    elif failure == 'key': op['key'] = 'missing'
    elif failure == 'foreign': op['key'] = 'caller'
    elif failure == 'json': request['metadata_json'] = '{"x":NaN}'
    elif failure == 'metadata_type': request['metadata_json'] = '[]'
    elif failure == 'missing_path': request.pop('output_path')
    elif failure == 'extra': request['model'] = {}
    elif failure == 'model_field': stored['model']['extra'] = True
    with RustWorkerSession(worker) as session:
        session.put('held', stored); session.put('caller', {'keep': True}); before = session.stats()
        with pytest.raises(ValueError): session.operation(op)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert not target.exists()

def test_file_limit_and_nonfinite_metadata_preserve_session(worker, tmp_path):
    model = RiverModel('Q1', 'Test', 1, 2, 4.0, [2, 1]); target = tmp_path/'river.json'; target.write_bytes(b'previous')
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        session.put('held', retained(model)); before = session.stats()
        for value, message in [('x'*100000, 'byte limit'), (float('nan'), 'JSON')]:
            model.metadata = {'x': value}
            with pytest.raises(ValueError, match=message):
                writer.write_model_json(model, target, backend='rust', rust_command=session, retained_model_key='held')
            assert session.stats() == before
    assert target.read_bytes() == b'previous' and not list(tmp_path.glob('.flussdiagramme-*'))

def test_held_writer_requires_owned_session(worker, tmp_path):
    with pytest.raises(ValueError, match='caller-owned'):
        writer.write_model_json(RiverModel('Q1', 'Test', 1, 2, 4.0, []), tmp_path/'out.json',
                                backend='rust', rust_command=worker, retained_model_key='held')
