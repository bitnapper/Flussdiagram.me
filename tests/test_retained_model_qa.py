"""Held-model QA preserves publication selection, diagnostics and caller ownership."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
from riverfahrplan import qa, pipeline
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_model_qa_rust import prepared, CASES
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data


def retained(graph, model):
    def record(obj):
        return None if obj is None else vars(obj).copy()
    public = {k: deepcopy(v) for k, v in vars(model).items()
              if k not in {'branches', 'source_branches', 'passages', 'source_waterbody', 'mouth_receiver'}}
    for key in ('branches', 'source_branches', 'passages'):
        public[key] = [record(o) for o in getattr(model, key)]
    for key in ('source_waterbody', 'mouth_receiver'):
        public[key] = record(getattr(model, key))
    if model.wikidata_id.startswith(('R', 'W')):
        public['river_id'] = public['wikidata_id']; public['wikidata_id'] = None
    return {'model': public, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [],
        'directed_votes': [], 'main_way_ids': list(graph.main_way_ids), 'main_way_parts': None,
        'main_edge_keys': list(graph.main_edge_keys), 'main_edge_order': list(graph.main_edge_keys)}}


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_all_qa_rules_from_held_model(case, backend, worker, monkeypatch):
    dataset, graph, model = prepared(case)
    expected = qa.collect_osm_qa_findings(dataset, graph, model)
    with RustWorkerSession(worker) as s:
        value = retained(graph, model)
        s.put('held', value); before = s.stats()
        # The held path must never read Python model/topology fields for serialization.
        context = NS()
        assert qa.collect_osm_qa_findings(dataset, graph if backend == 'compare' else context,
            model, backend=backend, rust_command=s, retained_model_key='held') == expected
        assert s.stats() == before
        assert s.get('held') == json.loads(json.dumps(value))


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('workers', [1, 2])
def test_real_batch_qa_matches_original_request(name, filename, identity, old, workers, worker):
    dataset = reference.load_case(filename, old)
    with RustWorkerSession(worker) as s:
        prepare(s, dataset)
        assert s.dataset_regional_model_batch('region', [job(identity)], include_graph=True,
            workers=workers)['jobs'][0]['status'] == 'ok'
        graph, model = read_retained_native_publication(s, 'result', identity)
        before = s.stats()
        expected = qa.collect_osm_qa_findings(dataset, graph, model, backend='compare', rust_command=s)
        assert qa.collect_osm_qa_findings(dataset, graph, model, backend='compare',
            rust_command=s, retained_model_key='result') == expected
        assert s.stats() == before


def test_invalid_requests_preserve_handles_and_session(worker):
    dataset, graph, model = prepared('base')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(graph, model)); s.put('caller', {'keep': True})
        before = s.stats()
        packet = {'op': 'model_qa', 'schema_version': 88, 'key': 'held',
                  'river_id': 'Q1', 'dataset': {'node_ids': [], 'ways': [], 'relations': []}}
        for changes in ({'schema_version': 87}, {'river_id': 'QOTHER'}, {'river_id': ''},
                        {'key': 'missing'}, {'key': 'caller'}, {'dataset': {'extra': []}},
                        {'dataset': {'node_ids': [1, 1], 'ways': [], 'relations': []}}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before
        assert s.get('caller') == {'keep': True}
        assert qa.collect_osm_qa_findings(dataset, graph, model, backend='compare',
            rust_command=s, retained_model_key='held') == []
    with pytest.raises(ValueError, match='caller-owned'):
        qa.collect_osm_qa_findings(dataset, graph, model, backend='rust',
            rust_command=worker, retained_model_key='held')


@pytest.mark.parametrize('backend', ['python', 'rust', 'compare'])
def test_pipeline_routes_only_native_qa_to_held_owner(backend, worker, tmp_path, monkeypatch):
    dataset = data()
    with RustWorkerSession(worker) as s:
        prepare(s, dataset)
        s.dataset_regional_model_batch('region', [job()], include_graph=True)
        calls = []; operation = s.operation
        def capture(packet, **kw):
            calls.append(deepcopy(packet)); return operation(packet, **kw)
        monkeypatch.setattr(s, 'operation', capture)
        model = pipeline.process('QTEST', dataset, tmp_path/'river.json', tmp_path/'river.svg',
            model_backend='native', qa_backend=backend, rust_command=s, native_model_key='result')
        packets = [p for p in calls if p['op'] == 'model_qa']
        assert len(packets) == (backend != 'python')
        if packets:
            assert set(packets[0]) == {'op', 'schema_version', 'key', 'river_id', 'dataset'}
            assert set(packets[0]['dataset']) == {'node_ids', 'ways', 'relations'}
        assert not [p for p in calls if p['op'] == 'call' and p.get('mode') == '--model-qa']
        assert model.wikidata_id == 'QTEST'


class Writes:
    def __init__(self, stream): self.stream = stream; self.frames = []
    def write(self, payload): self.frames.append(bytes(payload)); return self.stream.write(payload)
    def flush(self): return self.stream.flush()
    def __getattr__(self, name): return getattr(self.stream, name)


def test_actual_request_frames_shrink_without_model_or_topology(worker):
    dataset, graph, model = prepared('diagnostics')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(graph, model))
        stream = Writes(s.process.stdin); s.process.stdin = stream
        expected = qa.collect_osm_qa_findings(dataset, graph, model, backend='rust', rust_command=s)
        assert qa.collect_osm_qa_findings(dataset, graph, model, backend='rust',
            rust_command=s, retained_model_key='held') == expected
        legacy, held = stream.frames
        assert len(held) < len(legacy)
        packet = json.loads(held)['operation']
        assert packet['op'] == 'model_qa'
        assert set(packet['dataset']) == {'node_ids', 'spring_node_ids', 'ways', 'relations'}
        assert json.loads(legacy)['operation']['mode'] == '--model-qa'


def test_exact_adapter_selection_is_used_instead_of_stored_dataset(worker):
    dataset, graph, model = prepared('base')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(graph, model))
        # Mutating only the publication selection must affect QA evidence.
        dataset.ways[10].node_ids.append(999)
        expected = qa.collect_osm_qa_findings(dataset, graph, model)
        assert any(f.code == 'missing_main_way_nodes' for f in expected)
        assert qa.collect_osm_qa_findings(dataset, graph, model, backend='compare',
            rust_command=s, retained_model_key='held') == expected


def test_compare_detects_model_changed_after_retention(worker):
    dataset, graph, model = prepared('base')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(graph, model))
        model.main_path.reverse()
        with pytest.raises(ValueError, match='mismatch'):
            qa.collect_osm_qa_findings(dataset, graph, model, backend='compare',
                rust_command=s, retained_model_key='held')
