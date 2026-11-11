"""Native dispatch must not load the reference implementations."""
import os
from pathlib import Path
import subprocess
import sys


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
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).parents[1]/'src'), env.get('PYTHONPATH','')])
    result = subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
