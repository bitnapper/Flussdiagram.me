"""Published models and Wikidata tools must not depend on the build pipeline."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from flussdiagramme.model_io import load_river_model_file


def test_read_model_and_progress(tmp_path):
    path = tmp_path / 'river.json'
    path.write_text(json.dumps(dict(wikidata_id='Q200680', name='Uffe',
        source_node_id=1, mouth_node_id=2, main_length_km=3., main_path=[1, 2])))
    messages = []
    model = load_river_model_file(path, messages.append)
    assert model.name == 'Uffe' and model.main_path == [1, 2]
    assert len(messages) == 2 and '0 Nebenäste' in messages[-1]


def test_invalid_json_is_not_hidden(tmp_path):
    path = tmp_path / 'broken.json'
    path.write_text('{')
    with pytest.raises(json.JSONDecodeError):
        load_river_model_file(path)


@pytest.mark.parametrize('module', ['wikidata_import', 'wikidata_tributaries',
                                  'wikidata_waterbodies', 'model_io'])
def test_tools_import_with_build_dependencies_unavailable(module):
    # A fresh process prevents previously cached imports masking dependencies.
    code = '''
import importlib.abc
import sys
class BlockBuild(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'networkx', 'shapely', 'pyproj'} or fullname in {
            'flussdiagramme.pipeline', 'flussdiagramme.graph',
            'flussdiagramme.hydrology', 'flussdiagramme.svg_renderer',
            'flussdiagramme.geojson', 'flussdiagramme.regional'}:
            raise AssertionError('Unexpected build dependency: ' + fullname)
sys.meta_path.insert(0, BlockBuild())
__import__('flussdiagramme.' + sys.argv[1])
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    subprocess.run([sys.executable, '-c', code, module], env=env, check=True,
                   capture_output=True, text=True)
