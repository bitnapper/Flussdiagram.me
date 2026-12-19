"""CLI entry import boundary, including actual native PBF publication."""
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from test_catalogue_pbf import native_tools, make_pbf

SRC = Path(__file__).parents[1]/'src'
GUARD = '''
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('networkx', 'flussdiagramme.catalogue', 'flussdiagramme.graph',
                     'flussdiagramme.hydrology', 'flussdiagramme.pipeline', 'flussdiagramme.svg_renderer')
        if any(fullname == n or fullname.startswith(n + '.') for n in forbidden):
            raise AssertionError('reference import: ' + fullname)
sys.meta_path.insert(0, Guard())
from flussdiagramme.catalogue_cli import main
raise SystemExit(main())
'''


def isolated(*args):
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([str(SRC), env.get('PYTHONPATH', '')])
    return subprocess.run([sys.executable, '-c', GUARD, *map(str,args)],
                          env=env, capture_output=True, text=True, timeout=60)


def test_help_without_reference_imports():
    result = isolated('--help')
    assert result.returncode == 0, result.stdout + result.stderr


def test_invalid_native_inputs_before_reference_import(tmp_path):
    result = isolated('--backend', 'rust', '--osm-input', 'missing.json', '--output', tmp_path/'out.json')
    assert result.returncode == 2, result.stdout + result.stderr
    assert 'reference import' not in result.stderr
    assert not (tmp_path/'out.json').exists()


@pytest.mark.parametrize('bbox', [None, '9.9,49.9,10.1,50.1'])
def test_native_pbf_isolated_matches_json_input(native_tools, tmp_path, bbox):
    from flussdiagramme import catalogue_cli
    worker, osmium = native_tools
    data = json.loads((Path(__file__).parent/'fixtures/simple_river.json').read_text())
    source = make_pbf(data, tmp_path/'input.pbf', osmium)
    manifest = tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'rivers':[{'wikidata_id':'QTEST'}]}))
    expected, actual = tmp_path/'expected.json', tmp_path/'actual.json'
    common = ['--pbf-input', str(source), '--osmium-command', osmium, '--manifest', str(manifest)]
    if bbox: common += ['--region-bbox', bbox]
    from flussdiagramme.pbf import load_pbf_dataset
    filtered=tmp_path/'filtered.json'
    filtered.write_text(json.dumps(load_pbf_dataset(source,osmium).to_overpass_json()))
    json_args=['--osm-input',str(filtered),'--manifest',str(manifest)]
    if bbox:json_args+=['--region-bbox',bbox]
    assert catalogue_cli.main([*json_args,'--rust-command',worker,'--output',str(expected)]) == 0
    result = isolated(*common, '--rust-command', worker, '--output', actual)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(actual.read_text()) == json.loads(expected.read_text())


def test_mixed_inputs_match_json_input(native_tools, tmp_path):
    from flussdiagramme import catalogue_cli
    worker, osmium = native_tools
    fixture = Path(__file__).parent/'fixtures/simple_river.json'
    data = json.loads(fixture.read_text())
    source = make_pbf(data, tmp_path/'input.pbf', osmium)
    expected, actual = tmp_path/'json.json', tmp_path/'mixed.json'
    assert catalogue_cli.main(['--osm-input', str(fixture), '--output', str(expected)]) == 0
    assert catalogue_cli.main(['--osm-input', str(fixture), '--pbf-input', str(source),
        '--osmium-command', osmium, '--output', str(actual)]) == 0
    assert json.loads(actual.read_text()) == json.loads(expected.read_text())
