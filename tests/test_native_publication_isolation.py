"""Native publication must not import Python graph or hydrology algorithms."""
from pathlib import Path
import subprocess
import sys


def test_native_publication_without_reference_imports():
    src = Path(__file__).parents[1] / 'src'
    code = r'''
import importlib.abc
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from pathlib import Path
sys.path.insert(0, sys.argv[1])
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('networkx', 'riverfahrplan.graph', 'riverfahrplan.hydrology',
                   'riverfahrplan.pipeline', 'riverfahrplan.qa', 'riverfahrplan.svg_renderer',
                   'riverfahrplan.geojson')
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('reference import: ' + fullname)
sys.meta_path.insert(0, Guard())
from riverfahrplan import native_publication, native_model, json_writer_rust, native_svg, river_geojson_rust
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.structural_qa_rust import decode
from riverfahrplan.qa_finding import QaFinding
assert decode({'schema_version': 1, 'findings': []}) == []
class Worker(RustWorkerSession):
    def __init__(self):
        self._closed = True
    def get(self, key, *, pointer=''):
        assert pointer == '/model/metadata'
        return {'terminal_parent_connection': None}
    def model_metadata_plan(self, *args):
        return {'schema_version': 90, 'objects': []}
    def model_qa(self, *args):
        return {'schema_version': 1, 'findings': [{
            'code': 'named_waterway_without_wikidata', 'message': 'test finding',
            'severity': 'warning', 'wikidata_id': 'Q1', 'object_type': 'way',
            'osm_id': 10, 'details': None}]}
worker = Worker()
released = []
@contextmanager
def retained(*args, **kwargs):
    try:
        yield worker, 'model'
    finally:
        released.append(True)
native_model.retained_native_model = retained
view = native_publication.NativePublicationView('Q1', 'Test', 1.0, [1,2], 2, 1,
    2, 1, 0, 1, 0, (SimpleNamespace(qa_flags=['name_from_relation_missing_way_name'],
        kind='tributary', label='Bach', way_id=10, relation_id=20, junction_node_id=1),), None)
native_publication.read_view = lambda *args: view
writes = []
def write(model, path, **kwargs):
    assert model.metadata['qa_findings'][0]['code'] == 'named_waterway_without_wikidata'
    assert kwargs['retained_model_key'] == 'model'
    writes.append(path)
def render(model, path, **kwargs):
    assert model is view and kwargs['retained_model_key'] == 'model'
    if path == 'standalone.svg':
        assert kwargs['waterway_link_mode'] == 'standalone' and not kwargs['embedded']
    writes.append(path)
def collect_geojson(model, dataset, **kwargs):
    assert model.wikidata_id == 'Q1'
    assert kwargs['backend'] == 'rust' and kwargs['rust_command'] is worker
    assert kwargs['retained_model_key'] == 'model' and kwargs['reference'] is None
    writes.append(kwargs['output_path'])
json_writer_rust.write_model_json = write
native_svg.render_retained_svg = render
river_geojson_rust.collect = collect_geojson
messages = []
result = native_publication.process_single('Q1', SimpleNamespace(nodes={},ways={},relations={}),
    'river.json', 'river.svg', rust_command=worker, progress=messages.append, geojson_path='river.geojson')
assert result is view and writes == ['river.json', Path('river.geojson'), 'river.svg'] and released == [True]
assert 'GeoJSON: geschrieben nach river.geojson' in messages
assert any('test finding' in message for message in messages)
assert any('Name aus OSM-Relation 20' in message for message in messages)

# A held batch result already belongs to the caller. Reuse prepared QA and
# GeoJSON and leave the handle alive for the batch's cleanup.
writes.clear()
timings = {}
prepared_qa = worker.model_qa()
prepared_geojson = object()
worker.model_qa = lambda *args: (_ for _ in ()).throw(AssertionError('QA recomputed'))
def collect_prepared_geojson(model, dataset, **kwargs):
    assert kwargs['prepared_geojson'] is prepared_geojson
    collect_geojson(model, dataset, **kwargs)
river_geojson_rust.collect = collect_prepared_geojson
result = native_publication.process_held('Q1', SimpleNamespace(nodes={},ways={},relations={}),
    'river.json', 'river.svg', 'model', worker, geojson_path='river.geojson',
    prepared_qa=prepared_qa, prepared_geojson=prepared_geojson, phase_timings=timings,
    standalone_svg_path='standalone.svg', embedded=True, waterway_link_mode='host')
assert result is view and writes == ['river.json', Path('river.geojson'), 'river.svg', 'standalone.svg']
assert released == [True]
assert timings['model_stages_seconds'] == {}
assert 'native_model_decode_seconds' in timings and 'standalone_svg_seconds' in timings
'''
    result = subprocess.run([sys.executable, '-I', '-S', '-c', code, str(src)],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr


def test_legacy_aliases_preserve_record_and_diagnostic_identity():
    from riverfahrplan.qa import QaFinding as old
    from riverfahrplan.qa_finding import QaFinding
    from riverfahrplan.pipeline import _report_model_diagnostics
    from riverfahrplan.model_diagnostics import report_model_diagnostics
    assert old is QaFinding
    assert _report_model_diagnostics is report_model_diagnostics
    assert QaFinding('test', 'message', osm_id=12).as_dict() == {
        'code': 'test', 'severity': 'warning', 'message': 'message', 'osm_id': 12}
