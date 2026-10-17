"""Held-model metadata keeps exact adapter availability, tags and owner state."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
from riverfahrplan import metadata, pipeline
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_osm_metadata_rust import example
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data
from test_retained_model_qa import Writes


def retained(model, ids=(10, 10, 999)):
    model = json.loads(json.dumps(model, default=vars))
    if model['wikidata_id'].startswith(('R', 'W')):
        model['river_id'] = model['wikidata_id']; model['wikidata_id'] = None
    return {'model': model, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [],
        'directed_votes': [], 'main_way_ids': list(ids), 'main_way_parts': None,
        'main_edge_keys': [], 'main_edge_order': []}}


@pytest.mark.parametrize('identity', ['Q1', 'R20', 'W10', 'missing'])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('selection', ['full', 'reduced', 'relation_property'])
def test_roles_tags_and_exact_publication_selection(identity, backend, selection, worker):
    dataset, model = example(identity)
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        if selection == 'reduced':
            del dataset.nodes[1]; del dataset.ways[12]; del dataset.relations[21]
        if selection == 'relation_property':
            dataset.relations[20].osm_id = 99
        expected = metadata.collect_osm_metadata(dataset, model, [10, 10, 999])
        # Native held mode must not serialize Python model references or main IDs.
        actual = metadata.collect_osm_metadata(dataset, model if backend == 'compare' else NS(wikidata_id=identity),
            [10, 10, 999] if backend == 'compare' else None, backend=backend,
            rust_command=s, retained_model_key='held')
        assert actual == expected
        node = next(o for o in actual if o['object_type'] == 'node')
        assert list(node['tags']) == ['z', 'a']
        assert node['tags']['a'] is dataset.nodes[node['osm_id']].tags['a']
        assert s.stats() == before
        assert s.get('held') == retained(model)


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('workers', [1, 2])
def test_completed_batch_matches_free_metadata(name, filename, identity, old, workers, worker):
    dataset = reference.load_case(filename, old)
    with RustWorkerSession(worker) as s:
        prepare(s, dataset)
        assert s.dataset_regional_model_batch('region', [job(identity)], include_graph=True,
            workers=workers)['jobs'][0]['status'] == 'ok'
        graph, model = read_retained_native_publication(s, 'result', identity)
        before = s.stats()
        expected = metadata.collect_osm_metadata(dataset, model, graph.main_way_ids, backend='compare', rust_command=s)
        assert metadata.collect_osm_metadata(dataset, model, graph.main_way_ids, backend='compare',
            rust_command=s, retained_model_key='result') == expected
        assert s.stats() == before


def test_invalid_requests_and_model_projection_preserve_owner(worker):
    dataset, model = example()
    with RustWorkerSession(worker) as s:
        original = retained(model); s.put('held', original); s.put('caller', {'keep': True})
        broken = deepcopy(original); broken['model']['branches'][0]['way_id'] = 'bad'
        s.put('broken', broken); before = s.stats()
        packet = {'op': 'model_metadata', 'schema_version': 89, 'key': 'held', 'river_id': 'Q1',
                  'dataset': {'known_objects': {}, 'relations': []}}
        for changes in ({'schema_version': 88}, {'river_id': 'OTHER'}, {'river_id': ''},
                        {'key': 'missing'}, {'key': 'caller'}, {'key': 'broken'},
                        {'dataset': {'extra': []}},
                        {'dataset': {'known_objects': {'node': [1, 1]}, 'relations': []}}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before
        assert s.get('held') == original and s.get('caller') == {'keep': True}
        assert metadata.collect_osm_metadata(dataset, model, [10, 10, 999], backend='compare',
            rust_command=s, retained_model_key='held')
    with pytest.raises(ValueError, match='caller-owned'):
        metadata.collect_osm_metadata(dataset, model, [10], backend='rust', rust_command=worker,
            retained_model_key='held')


@pytest.mark.parametrize('backend', ['python', 'rust', 'compare'])
def test_pipeline_artifacts_and_routing_match_free_metadata(backend, worker, tmp_path, monkeypatch):
    dataset = data()
    with RustWorkerSession(worker) as s:
        prepare(s, dataset); s.dataset_regional_model_batch('region', [job()], include_graph=True)
        modern = pipeline.collect_osm_metadata
        def legacy(*args, **kw):
            kw.pop('retained_model_key', None); return modern(*args, **kw)
        def run(name):
            target = tmp_path/name; target.mkdir()
            model = pipeline.process('QTEST', dataset, target/'river.json', target/'river.svg',
                geojson_path=target/'river.geojson', model_backend='native', metadata_backend=backend,
                rust_command=s, native_model_key='result')
            return model.as_dict(), {p.name: p.read_bytes() for p in target.iterdir()}
        monkeypatch.setattr(pipeline, 'collect_osm_metadata', legacy)
        expected = run('before')
        monkeypatch.setattr(pipeline, 'collect_osm_metadata', modern)
        calls = []; operation = s.operation
        def capture(packet, **kw): calls.append(deepcopy(packet)); return operation(packet, **kw)
        monkeypatch.setattr(s, 'operation', capture)
        before = s.stats()
        assert run('after') == expected
        assert s.stats() == before
        packets = [p for p in calls if p['op'] == 'model_metadata']
        assert len(packets) == (backend != 'python')
        if packets:
            assert set(packets[0]) == {'op', 'schema_version', 'key', 'river_id', 'dataset'}
            assert set(packets[0]['dataset']) == {'known_objects', 'relations'}
        assert not [p for p in calls if p['op'] == 'call' and p.get('mode') == '--osm-metadata']


def test_actual_request_frames_are_smaller(worker):
    dataset, model = example()
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); stream = Writes(s.process.stdin); s.process.stdin = stream
        expected = metadata.collect_osm_metadata(dataset, model, [10, 10, 999], backend='rust', rust_command=s)
        assert metadata.collect_osm_metadata(dataset, model, None, backend='rust',
            rust_command=s, retained_model_key='held') == expected
        legacy, held = stream.frames
        assert len(held) < len(legacy)
        assert json.loads(held)['operation']['op'] == 'model_metadata'


def test_compare_detects_python_model_changed_after_retention(worker):
    dataset, model = example()
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); model.events.clear()
        with pytest.raises(ValueError, match='mismatch'):
            metadata.collect_osm_metadata(dataset, model, [10, 10, 999], backend='compare',
                rust_command=s, retained_model_key='held')


def test_held_response_uses_existing_decoder(worker, monkeypatch):
    dataset, model = example()
    with RustWorkerSession(worker) as s:
        monkeypatch.setattr(s, 'model_metadata', lambda *a, **kw: {'schema_version': True, 'objects': []})
        with pytest.raises(ValueError, match='metadata response'):
            metadata.collect_osm_metadata(dataset, model, [], backend='rust',
                rust_command=s, retained_model_key='held')
