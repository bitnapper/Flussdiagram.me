"""Real-worker CLI proof of the complete native publication import boundary."""
from pathlib import Path
import os
import subprocess
import sys
import pytest
from riverfahrplan.pipeline import process
from riverfahrplan.osm_acquisition import load_dataset_file
from test_graph_rust import worker

FIXTURE = Path(__file__).parent / 'fixtures/simple_river.json'

GUARD = '''
import importlib.abc
import sys
sys.path.insert(0, sys.argv.pop(1))
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('networkx', 'riverfahrplan.graph', 'riverfahrplan.hydrology',
                   'riverfahrplan.pipeline', 'riverfahrplan.qa', 'riverfahrplan.svg_renderer')
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('reference implementation imported: ' + fullname)
sys.meta_path.insert(0, Guard())
from riverfahrplan import native_model
from riverfahrplan.model import RiverModel
from riverfahrplan.worker_session import RustWorkerSession
original_get = RustWorkerSession.get
def get(self, key, *, pointer='', **kwargs):
    assert pointer == '/model/metadata', 'complete model/graph transferred'
    return original_get(self, key, pointer=pointer, **kwargs)
RustWorkerSession.get = get
def forbidden(*args, **kwargs):
    raise AssertionError('Python model/graph reconstruction')
native_model._restore = forbidden
native_model._decode = forbidden
RiverModel.from_dict = forbidden
from riverfahrplan.cli import main
raise SystemExit(main())
'''


@pytest.mark.parametrize('layout,link_mode', [('compact', 'direct'), ('wide', 'none'),
                                             ('metro', 'host'), ('metro', 'standalone')])
def test_native_cli_end_to_end_without_reference_imports(worker, tmp_path, layout, link_mode):
    dataset = load_dataset_file(FIXTURE)
    baseline, isolated = tmp_path/'baseline', tmp_path/'isolated'
    baseline.mkdir()
    isolated.mkdir()
    process('QTEST', dataset, baseline/'river.json', baseline/'river.svg',
        geojson_path=baseline/'river.geojson', model_backend='native', rust_command=worker,
        layout_preset=layout, waterway_link_mode=link_mode, vertical_scale='proportional',
        debug=True, legend=True, show_fish_passes=True, show_unnamed_tributaries=True)
    result = subprocess.run([sys.executable, '-c', GUARD,
        str(Path(__file__).parents[1]/'src'), 'QTEST', '--osm-input', str(FIXTURE),
        '--model-backend', 'native', '--rust-command', worker,
        '--river-json-output', str(isolated/'river.json'), '--svg-output', str(isolated/'river.svg'),
        '--geojson-output', str(isolated/'river.geojson'), '--layout-preset', layout,
        '--waterway-link-mode', link_mode, '--vertical-scale', 'proportional',
        '--debug', '--legend', '--show-fish-passes', '--show-unnamed-tributaries', '--quiet'],
        env=os.environ.copy(), capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Fertig:' in result.stdout
    for name in ('river.json', 'river.svg', 'river.geojson'):
        assert (isolated/name).read_bytes() == (baseline/name).read_bytes()
