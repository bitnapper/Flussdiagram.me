"""Held-model GeoJSON keeps exact mapped geometry and transactional publication."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
from riverfahrplan import geojson, pipeline
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_river_geojson_rust import prepared, CASES
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data
from test_retained_model_qa import Writes


def retained(model):
    value = json.loads(json.dumps(model, default=vars))
    if value['wikidata_id'].startswith(('R', 'W')):
        value['river_id'] = value['wikidata_id']; value['wikidata_id'] = None
    return {'model': value, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [],
        'directed_votes': [], 'main_way_ids': [], 'main_way_parts': None,
        'main_edge_keys': [], 'main_edge_order': []}}


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_geometry_order_labels_identity_and_file_bytes(case, backend, worker, tmp_path):
    dataset, model = prepared(case)
    expected = geojson.river_geojson(model, dataset)
    expected_bytes = json.dumps(expected, ensure_ascii=False, separators=(',', ':')).encode()
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        assert geojson.river_geojson(model, dataset, backend=backend, rust_command=s,
            retained_model_key='held') == expected
        path = tmp_path/'river.geojson'; path.write_bytes(b'previous artifact')
        geojson.write_river_geojson(model, dataset, path, backend=backend, rust_command=s,
            retained_model_key='held')
        assert path.read_bytes() == expected_bytes
        assert not list(tmp_path.glob('.riverfahrplan-*'))
        assert s.stats() == before and s.get('held') == retained(model)


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('workers', [1, 2])
def test_real_batch_model_matches_free_geojson(name, filename, identity, old, workers, worker, tmp_path):
    dataset = reference.load_case(filename, old)
    with RustWorkerSession(worker) as s:
        prepare(s, dataset)
        assert s.dataset_regional_model_batch('region', [job(identity)], include_graph=True,
            workers=workers)['jobs'][0]['status'] == 'ok'
        _, model = read_retained_native_publication(s, 'result', identity)
        before = s.stats()
        expected = tmp_path/'free.geojson'; actual = tmp_path/'held.geojson'
        geojson.write_river_geojson(model, dataset, expected, backend='compare', rust_command=s)
        geojson.write_river_geojson(model, dataset, actual, backend='compare', rust_command=s,
            retained_model_key='result')
        assert actual.read_bytes() == expected.read_bytes()
        assert s.stats() == before


@pytest.mark.parametrize('failure', ['response', 'compare', 'geometry'])
def test_file_survives_decoder_comparison_and_geometry_failures(failure, worker, tmp_path, monkeypatch):
    dataset, model = prepared('base')
    target = tmp_path/'river.geojson'; target.write_bytes(b'keep original')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        if failure == 'response':
            operation = s.model_geojson_file
            def invalid(*args, **kw):
                result = operation(*args, **kw); result['schema_version'] = True; return result
            monkeypatch.setattr(s, 'model_geojson_file', invalid)
        if failure == 'compare': model.events[0].label = 'changed after retention'
        if failure == 'geometry': del dataset.nodes[1]
        with pytest.raises(ValueError):
            geojson.write_river_geojson(model, dataset, target, backend='compare', rust_command=s,
                retained_model_key='held')
        assert target.read_bytes() == b'keep original'
        assert not list(tmp_path.glob('.riverfahrplan-*'))
        assert s.stats() == before


def test_owner_schema_and_dataset_errors_do_not_write_or_mutate(worker, tmp_path):
    dataset, model = prepared('base')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); s.put('caller', {'keep': True}); before = s.stats()
        path = tmp_path/'must-not-exist.geojson'
        packet = {'op': 'model_geojson', 'schema_version': 91, 'key': 'held', 'river_id': 'Q1',
                  'dataset': {'nodes': [], 'ways': [], 'relations': [], 'output_path': str(path)}}
        for changes in ({'schema_version': 90}, {'river_id': 'OTHER'}, {'river_id': ''},
                        {'key': 'missing'}, {'key': 'caller'}, {'dataset': {'extra': []}}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before and not path.exists()
        assert s.get('caller') == {'keep': True}
    with pytest.raises(ValueError, match='caller-owned'):
        geojson.river_geojson(model, dataset, backend='rust', rust_command=worker,
            retained_model_key='held')


def test_model_references_are_not_reserialized_and_actual_request_shrinks(worker):
    dataset, model = prepared('side')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); stream = Writes(s.process.stdin); s.process.stdin = stream
        expected = geojson.river_geojson(model, dataset, backend='rust', rust_command=s)
        header = NS(**{k: getattr(model, k) for k in ('wikidata_id', 'name', 'main_path',
            'source_node_id', 'mouth_node_id', 'main_length_km')})
        assert geojson.river_geojson(header, dataset, backend='rust', rust_command=s,
            retained_model_key='held') == expected
        free, roots, held = stream.frames
        assert len(roots) + len(held) < len(free)
        assert json.loads(roots)["operation"]["op"] == "model_geojson_roots"
        packet = json.loads(held)['operation']
        assert packet['op'] == 'model_geojson'
        assert set(packet['dataset']) == {'nodes', 'ways', 'relations'}


@pytest.mark.parametrize('backend', ['python', 'rust', 'compare'])
def test_pipeline_outputs_and_routing_match_free_geojson(backend, worker, tmp_path, monkeypatch):
    dataset = data()
    with RustWorkerSession(worker) as s:
        prepare(s, dataset); s.dataset_regional_model_batch('region', [job()], include_graph=True)
        modern = pipeline.write_river_geojson
        def legacy(*args, **kw):
            kw.pop('retained_model_key', None); return modern(*args, **kw)
        def run(name):
            target = tmp_path/name; target.mkdir()
            model = pipeline.process('QTEST', dataset, target/'river.json', target/'river.svg',
                geojson_path=target/'river.geojson', model_backend='native', geojson_backend=backend,
                rust_command=s, native_model_key='result')
            return model.as_dict(), {p.name: p.read_bytes() for p in target.iterdir()}
        monkeypatch.setattr(pipeline, 'write_river_geojson', legacy); expected = run('before')
        monkeypatch.setattr(pipeline, 'write_river_geojson', modern)
        calls = []; operation = s.operation
        def capture(packet, **kw): calls.append(deepcopy(packet)); return operation(packet, **kw)
        monkeypatch.setattr(s, 'operation', capture); before = s.stats()
        assert run('after') == expected and s.stats() == before
        packets = [p for p in calls if p['op'] == 'model_geojson_file']
        assert len(packets) == (backend != 'python')
        if packets: assert set(packets[0]['dataset']) == {'nodes', 'ways', 'relations', 'output_path'}
        assert not [p for p in calls if p['op'] == 'call' and p.get('mode') == '--river-geojson']
