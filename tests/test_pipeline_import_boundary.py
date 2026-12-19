"""Only the Rust build ships; helper entry points import without old algorithms."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import pytest

ROOT=Path(__file__).parents[1]
RETIRED=('graph','hydrology','regional','pipeline','svg_renderer','waterbody_radial',
         'areas','transfers','side_networks','metro_layout')

def test_duplicate_build_modules_are_absent():
    for name in RETIRED:assert not (ROOT/'src/flussdiagramme'/f'{name}.py').exists()
    for path in (ROOT/'src/flussdiagramme').glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node,ast.Import):assert all(a.name!='networkx' for a in node.names)
            if isinstance(node,ast.ImportFrom):assert node.module!='networkx'

@pytest.mark.parametrize('entry',['cli','regional_cli','manifest','catalogue_cli','web_assets','native_publication'])
def test_entries_import_without_reference_algorithms(entry):
    code="""
import importlib.abc,importlib,sys
sys.path.insert(0,sys.argv[1])
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,*args):
  if fullname=='networkx' or fullname in {'flussdiagramme.'+n for n in sys.argv[3:]}:
   raise AssertionError('Retired build dependency: '+fullname)
sys.meta_path.insert(0,Guard())
importlib.import_module('flussdiagramme.'+sys.argv[2])
"""
    subprocess.run([sys.executable,'-I','-S','-c',code,str(ROOT/'src'),entry,*RETIRED],check=True,capture_output=True,text=True)

@pytest.mark.parametrize('entry',['cli','regional_cli','manifest','catalogue_cli','admin_svg'])
def test_public_parsers_have_no_python_or_compare_backend(entry):
    if entry=='admin_svg':return  # Its parser is built in main; the CLI has no backend flag.
    import importlib
    parser=importlib.import_module('flussdiagramme.'+entry).make_parser()
    for action in parser._actions:
        if action.choices:assert not {'python','compare'} & set(action.choices)


def test_single_native_publication_with_lake_passage(worker, tmp_path):
    import json
    from flussdiagramme.native_publication import process_single
    from test_fish_pass_areas import dataset
    data = dataset('middle', False)
    data.ways[100].tags.update(water='lake', name='Testsee')
    result = process_single('Q1', data, tmp_path/'river.json', tmp_path/'river.svg',
                            geojson_path=tmp_path/'river.geojson', rust_command=worker)
    assert result.passage_count == 1
    model = json.loads((tmp_path/'river.json').read_text())
    assert model['passages'][0]['kind'] == 'lake'
    assert model['passages'][0]['osm_id'] == 100
    assert model['metadata']['qa_findings']
    assert json.loads((tmp_path/'river.geojson').read_text())['features']
    assert '<svg' in (tmp_path/'river.svg').read_text()


from test_graph_rust import worker
