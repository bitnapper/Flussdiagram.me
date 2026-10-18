"""GeoJSON file acknowledgements preserve bounded validation and atomic targets."""
import json
from pathlib import Path
import pytest
from riverfahrplan import geojson
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_river_geojson_rust import prepared
from test_retained_model_geojson import retained
from test_native_publication_view import Capture
from test_retained_model_qa import Writes


def test_actual_file_reply_is_small_and_file_bytes_match_schema91(worker, tmp_path, monkeypatch):
    dataset, model = prepared('side')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        s._responses = Capture(s._responses); stream = Writes(s.process.stdin); s.process.stdin = stream
        modern = s.model_geojson_file
        def legacy(key, identity, request):
            result = s.model_geojson(key, identity, request)
            assert set(result) == {'schema_version', 'geojson'}
            return {'schema_version': 92, 'river_id': identity,
                    'output_path': request['output_path'], 'bytes': Path(request['output_path']).stat().st_size}
        monkeypatch.setattr(s, 'model_geojson_file', legacy)
        first = tmp_path/'before.geojson'
        geojson.write_river_geojson(model, dataset, first, backend='compare', rust_command=s, retained_model_key='held')
        monkeypatch.setattr(s, 'model_geojson_file', modern)
        second = tmp_path/'after.geojson'
        geojson.write_river_geojson(model, dataset, second, backend='compare', rust_command=s, retained_model_key='held')
        assert first.read_bytes() == second.read_bytes()
        assert s._responses.sizes[3] < s._responses.sizes[1]
        assert [json.loads(f)['operation']['op'] for f in stream.frames] == ['model_geojson_roots', 'model_geojson', 'model_geojson_roots', 'model_geojson_file']
        assert s.stats() == before
        assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('corruption', ['schema', 'bool_schema', 'identity', 'path', 'bool_bytes',
    'zero_bytes', 'negative_bytes', 'short_bytes', 'long_bytes', 'extra', 'missing',
    'missing_file', 'invalid_json', 'invalid_utf8', 'collection', 'coordinates', 'main_order', 'noncanonical_bytes'])
def test_acknowledgement_and_file_corruption_never_replace_target(corruption, worker, tmp_path, monkeypatch):
    dataset, model = prepared('side')
    target = tmp_path/'river.geojson'; target.write_bytes(b'keep original')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats(); operation = s.model_geojson_file
        def corrupt(*args, **kw):
            value = operation(*args, **kw)
            path = Path(value['output_path'])
            if corruption == 'schema': value['schema_version'] = 91
            if corruption == 'bool_schema': value['schema_version'] = True
            if corruption == 'identity': value['river_id'] = 'OTHER'
            if corruption == 'path': value['output_path'] = str(tmp_path/'wrong.geojson')
            if corruption == 'bool_bytes': value['bytes'] = True
            if corruption == 'zero_bytes': value['bytes'] = 0
            if corruption == 'negative_bytes': value['bytes'] = -1
            if corruption == 'short_bytes': value['bytes'] -= 1
            if corruption == 'long_bytes': value['bytes'] += 1
            if corruption == 'extra': value['extra'] = True
            if corruption == 'missing': del value['bytes']
            if corruption == 'missing_file': path.unlink()
            if corruption in {'invalid_json', 'invalid_utf8', 'collection', 'coordinates', 'main_order', 'noncanonical_bytes'}:
                if corruption == 'invalid_json': content = b'not JSON'
                elif corruption == 'invalid_utf8': content = b'\xff\xfe'
                elif corruption == 'noncanonical_bytes': content = b' ' + path.read_bytes() + b'\n'
                else:
                    data = json.loads(path.read_bytes())
                    if corruption == 'collection': data['type'] = 'invalid'
                    if corruption == 'coordinates': data['features'][0]['geometry']['coordinates'][0] = [999, 999]
                    if corruption == 'main_order': data['features'][0]['geometry']['coordinates'].reverse()
                    content = json.dumps(data).encode()
                path.write_bytes(content); value['bytes'] = len(content)
            return value
        monkeypatch.setattr(s, 'model_geojson_file', corrupt)
        with pytest.raises(ValueError):
            geojson.write_river_geojson(model, dataset, target, backend='compare' if corruption == 'noncanonical_bytes' else 'rust', rust_command=s, retained_model_key='held')
        assert target.read_bytes() == b'keep original'
        assert not list(tmp_path.glob('.riverfahrplan-*'))
        assert s.stats() == before


def test_file_payload_limit_is_enforced_before_loading_and_session_stays_usable(worker, tmp_path):
    dataset, model = prepared('base'); model.events *= 50
    target = tmp_path/'river.geojson'; target.write_bytes(b'keep original')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        s._response_limit = 1024
        with pytest.raises(ValueError, match='file byte limit'):
            geojson.write_river_geojson(model, dataset, target, backend='rust', rust_command=s, retained_model_key='held')
        assert target.read_bytes() == b'keep original'
        assert not list(tmp_path.glob('.riverfahrplan-*'))
        assert s.stats() == before


def test_schema92_requires_a_file_and_keeps_source_handles(worker, tmp_path):
    dataset, model = prepared('base')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); s.put('caller', {'keep': True}); before = s.stats()
        packet = {'op': 'model_geojson_file', 'schema_version': 92, 'key': 'held',
                  'river_id': 'Q1', 'dataset': {'nodes': [], 'ways': [], 'relations': []}}
        for changes in ({}, {'schema_version': 91}, {'key': 'missing'}, {'key': 'caller'},
                        {'river_id': 'OTHER'}, {'dataset': {'extra': []}}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before
        assert s.get('caller') == {'keep': True}
        # The in-memory API intentionally retains its full schema-91 reply.
        value = geojson.river_geojson(model, dataset, backend='compare', rust_command=s, retained_model_key='held')
        assert value['type'] == 'FeatureCollection'
