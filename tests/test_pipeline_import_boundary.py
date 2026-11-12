"""Native dispatch must not load the reference implementations."""
import os
from pathlib import Path
import subprocess
import sys


def _run_isolated(code, *args):
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).parents[1]/'src'), env.get('PYTHONPATH','')])
    result = subprocess.run([sys.executable, '-c', code, *args], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_compact_native_dispatch_without_reference_imports():
    code = '''
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('networkx', 'riverfahrplan.graph', 'riverfahrplan.hydrology',
                     'riverfahrplan.qa', 'riverfahrplan.metadata', 'riverfahrplan.svg_renderer',
                     'riverfahrplan.geojson')
        if any(fullname == n or fullname.startswith(n + '.') for n in forbidden):
            raise AssertionError('reference imported: ' + fullname)
sys.meta_path.insert(0, Guard())
from riverfahrplan import pipeline, native_publication
from riverfahrplan.worker_session import RustWorkerSession
session = object.__new__(RustWorkerSession)
session._closed = True
calls = []
sentinel = object()
def prepared(*args, **kwargs):
    calls.append((args, kwargs))
    return sentinel
native_publication.process_prepared = prepared
options = dict(model_backend='native', rust_command=session, native_model_key='held',
    prepared_metadata={'metadata':1}, prepared_geojson={'geojson':1}, prepared_qa={'qa':1},
    compact_native_publication=True, geojson_path='river.geojson', layout_preset='wide')
assert pipeline.process('QTEST', None, 'river.json', 'river.svg', **options) is sentinel
args, kwargs = calls.pop()
assert args[:6] == ('QTEST', None, 'river.json', 'river.svg', 'held', session)
assert args[6:] == ({'metadata':1}, {'geojson':1}, {'qa':1})
assert kwargs['layout_preset'] == 'wide'
assert kwargs['geojson_path'] == 'river.geojson'
options['prepared_metadata'] = None
try:
    pipeline.process('QTEST', None, 'river.json', 'river.svg', **options)
except ValueError as error:
    assert 'Compact native publication requires' in str(error)
else:
    raise AssertionError('invalid prepared request accepted')
assert not calls
'''
    _run_isolated(code)


def test_regional_compact_publication_bypasses_pipeline_and_svg_renderer(tmp_path):
    code = '''
import importlib.abc
from pathlib import Path
import sys
from types import SimpleNamespace

class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('riverfahrplan.pipeline', 'riverfahrplan.svg_renderer'):
            raise AssertionError('reference imported: ' + fullname)

sys.meta_path.insert(0, Guard())
from riverfahrplan import native_publication, native_svg, regional
from riverfahrplan.worker_session import RustWorkerSession

session = object.__new__(RustWorkerSession)
session._closed = True
case = Path(sys.argv[1])
options = dict(model_backend='native', rust_command=session, native_model_key='held',
    prepared_metadata={'metadata': 1}, prepared_geojson={'geojson': 1}, prepared_qa={'qa': 1},
    compact_native_publication=True)

# Reject incomplete publication records before reading the worker.
invalid = dict(options, prepared_metadata=None)
result, _, _, _, _ = regional._render_river_case('QTEST', None, case, 'wide', 'uniform',
    None, **invalid)
assert result['status'] == 'error' and 'Compact native publication requires' in result['message']

view = SimpleNamespace(name='Testfluss')
calls = []
def publish(river_id, dataset, river_json, svg, key, worker, metadata, geojson, qa, **kwargs):
    assert (river_id, dataset, river_json, svg) == (
        'QTEST', None, case / 'river.json', case / 'QTEST.svg')
    assert (key, worker, metadata, geojson, qa) == (
        'held', session, {'metadata': 1}, {'geojson': 1}, {'qa': 1})
    assert kwargs['embedded'] and kwargs['waterway_link_mode'] == 'host'
    assert kwargs['geojson_path'] == case / 'QTEST.geojson'
    assert kwargs['layout_preset'] == 'wide' and kwargs['vertical_scale'] == 'uniform'
    calls.append('publish')
    return view

def render(model, output, **kwargs):
    assert model is view and output == case / 'QTEST-standalone.svg'
    assert kwargs['rust_command'] is session and kwargs['retained_model_key'] == 'held'
    assert kwargs['waterway_link_mode'] == 'standalone' and kwargs['layout_preset'] == 'wide'
    calls.append('standalone')

native_publication.process_prepared = publish
native_svg.render_retained_svg = render
result, _, _, _, timings = regional._render_river_case('QTEST', None, case, 'wide', 'uniform',
    None, standalone_svg=True, **options)
assert result == {'wikidata_id': 'QTEST', 'name': 'Testfluss', 'status': 'ok'}, result
assert calls == ['publish', 'standalone']
assert 'standalone_svg_seconds' in timings
'''
    _run_isolated(code, str(tmp_path))


def test_full_native_pipeline_uses_native_metadata_qa_and_geojson():
    code = '''
import importlib.abc
import sys
from types import SimpleNamespace

class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('riverfahrplan.metadata', 'riverfahrplan.qa', 'riverfahrplan.geojson'):
            raise AssertionError('reference imported: ' + fullname)

sys.meta_path.insert(0, Guard())
from riverfahrplan import json_writer_rust, model_qa_rust, native_model, osm_metadata_rust
from riverfahrplan import pipeline, river_geojson_rust
from riverfahrplan.worker_session import RustWorkerSession

session = object.__new__(RustWorkerSession)
session._closed = True
dataset = object()
facts = SimpleNamespace(node_count=2, edge_count=1, main_way_ids={42})
model = SimpleNamespace(main_length_km=2.0, events=[], branches=[], passages=[],
                        metadata={}, source_waterbody=None, source_node_id=7)
calls = []

def collect_metadata(source, view, main_way_ids, **kwargs):
    assert (source, view, main_way_ids) == (dataset, model, {42})
    assert kwargs == dict(backend='rust', rust_command=session, reference=None,
                          retained_model_key=key)
    calls.append('metadata')
    return [{'osm_id': 42}]

def collect_qa(source, graph, view, **kwargs):
    assert (source, graph, view) == (dataset, facts, model)
    assert kwargs == dict(backend='rust', rust_command=session, reference=None,
                          retained_model_key=key, prepared_qa=prepared_qa)
    calls.append('qa')
    return []

def write_geojson(view, source, path, **kwargs):
    assert (view, source, path) == (model, dataset, 'river.geojson')
    assert kwargs['rust_command'] is session and kwargs['retained_model_key'] == key
    assert kwargs['prepared_geojson'] is prepared_geojson
    calls.append('geojson')

native_model.native_model_result = lambda *args, **kwargs: (facts, model)
native_model.read_retained_native_publication = lambda *args: (facts, model)
osm_metadata_rust.collect = collect_metadata
model_qa_rust.collect = collect_qa
river_geojson_rust.write = write_geojson
json_writer_rust.write_model_json = lambda *args, **kwargs: None
pipeline.render_svg = lambda *args, **kwargs: None

for key in (None, 'held'):
    prepared_qa = {'qa': 1} if key else None
    prepared_geojson = {'geojson': 1} if key else None
    assert pipeline.process('QTEST', dataset, 'river.json', 'river.svg',
        model_backend='native', rust_command=session, native_model_key=key,
        geojson_path='river.geojson', prepared_qa=prepared_qa,
        prepared_geojson=prepared_geojson) is model
    assert calls == ['metadata', 'qa', 'geojson']
    assert model.metadata == {'osm_objects': [{'osm_id': 42}], 'qa_findings': []}
    calls.clear()
'''
    _run_isolated(code)
