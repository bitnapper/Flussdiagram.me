"""Held-model QA preserves publication selection, diagnostics and caller ownership."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
import native_test_api as qa
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_model_qa_rust import prepared, CASES
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data

def retained(graph, model):

    def record(obj):
        return None if obj is None else vars(obj).copy()
    public = {k: deepcopy(v) for k, v in vars(model).items() if k not in {'branches', 'source_branches', 'passages', 'source_waterbody', 'mouth_receiver'}}
    for key in ('branches', 'source_branches', 'passages'):
        public[key] = [record(o) for o in getattr(model, key)]
    for key in ('source_waterbody', 'mouth_receiver'):
        public[key] = record(getattr(model, key))
    if model.wikidata_id.startswith(('R', 'W')):
        public['river_id'] = public['wikidata_id']
        public['wikidata_id'] = None
    return {'model': public, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [], 'directed_votes': [], 'main_way_ids': list(graph.main_way_ids), 'main_way_parts': None, 'main_edge_keys': list(graph.main_edge_keys), 'main_edge_order': list(graph.main_edge_keys)}}

class Writes:

    def __init__(self, stream):
        self.stream = stream
        self.frames = []

    def write(self, payload):
        self.frames.append(bytes(payload))
        return self.stream.write(payload)

    def flush(self):
        return self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)

def test_actual_request_frames_shrink_without_model_or_topology(worker):
    dataset, graph, model = prepared('diagnostics')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(graph, model))
        stream = Writes(s.process.stdin)
        s.process.stdin = stream
        expected = qa.collect_osm_qa_findings(dataset, graph, model, backend='rust', rust_command=s)
        assert qa.collect_osm_qa_findings(dataset, graph, model, backend='rust', rust_command=s, retained_model_key='held') == expected
        legacy, held = stream.frames
        assert len(held) < len(legacy)
        packet = json.loads(held)['operation']
        assert packet['op'] == 'model_qa'
        assert set(packet['dataset']) == {'node_ids', 'spring_node_ids', 'ways', 'relations'}
        assert json.loads(legacy)['operation']['mode'] == '--model-qa'
