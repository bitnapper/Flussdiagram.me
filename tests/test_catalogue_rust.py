import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import pytest
from riverfahrplan.catalogue_rust import write_raw_rust_catalogue
from riverfahrplan.osm import OsmDataset
FIXTURES = Path(__file__).parent / 'fixtures'
CASES = json.loads((FIXTURES / 'catalogue_reference.json').read_text())['cases']

@pytest.fixture
def worker():
    command = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not command:
        pytest.skip('optional Rust binary not configured')
    assert Path(command).is_file(), 'configured Rust worker must exist'
    return Path(command).resolve()

def load(filename='simple_river.json'):
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES / filename).read_text()))
    return dataset

@pytest.mark.parametrize('case', CASES)
def test_raw_rust_export_matches_frozen_catalogue(case, worker, tmp_path, monkeypatch):

    def forbidden(*args, **kwargs):
        raise AssertionError('Python grouping must not be used')
    pass
    pass
    phases = {}
    path = tmp_path / 'raw.geojson'
    write_raw_rust_catalogue(load(case['fixture']), path, case['diagram_ids'], case['region_bbox'], command=worker, phase_times=phases)
    canonical = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
    assert canonical(json.loads(path.read_text())) == canonical(case['catalogue'])
    assert set(phases) == {'raw_request_file_seconds', 'worker_call_seconds', 'export_finalize_seconds', 'rust_receive_seconds', 'rust_grouping_seconds', 'rust_geometry_seconds', 'rust_file_seconds'}
    assert all((type(v) is float and v >= 0 for v in phases.values()))
    assert not list(tmp_path.glob('catalogue-raw-*'))

@pytest.mark.parametrize('failure', ['existing', 'timeout', 'exit', 'confirmation'])
def test_raw_export_failure_preserves_outputs_and_cleans_transport(failure, tmp_path, monkeypatch):
    path = tmp_path / 'output.geojson'
    if failure == 'existing':
        path.write_text('existing')

    def run(command, **kwargs):
        if failure == 'timeout':
            raise subprocess.TimeoutExpired('worker', 1)
        Path(command[2]).write_text('partial')
        return SimpleNamespace(returncode=1 if failure == 'exit' else 0, stdout='{}', stderr='failed')
    monkeypatch.setattr('riverfahrplan.catalogue_rust.subprocess.run', run)
    with pytest.raises(ValueError, match='Rust-Katalog'):
        write_raw_rust_catalogue(load(), path, command='worker', phase_times={})
    assert list(tmp_path.glob('catalogue-raw-*')) == []
    if failure == 'existing':
        assert path.read_text() == 'existing'
    else:
        assert not path.exists()

def test_json_catalogue_cli_uses_native_fixed_fixture(worker,tmp_path):
    from riverfahrplan import catalogue_cli
    output=tmp_path/'catalogue.geojson'
    assert catalogue_cli.main(['--osm-input',str(FIXTURES/'simple_river.json'),'--output',str(output),'--rust-command',str(worker)])==0
    expected=next(case for case in CASES if case['fixture']=='simple_river.json' and not case['diagram_ids'] and case['region_bbox'] is None)
    assert json.loads(output.read_bytes())==expected['catalogue']


def test_json_catalogue_cli_missing_worker_preserves_output(tmp_path, monkeypatch, capsys):
    from riverfahrplan import catalogue_cli, cli
    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path))
    output = tmp_path / 'catalogue.geojson'
    output.write_bytes(b'existing')
    common = ['--osm-input', str(FIXTURES / 'simple_river.json'), '--output', str(output)]
    with pytest.raises(SystemExit) as error:
        catalogue_cli.main(common)
    assert error.value.code == 2
    assert 'Rust-Worker fehlt' in capsys.readouterr().err
    assert output.read_bytes() == b'existing'
    with pytest.raises(SystemExit): catalogue_cli.main([*common, '--backend', 'python'])
    assert output.read_bytes()==b'existing'
