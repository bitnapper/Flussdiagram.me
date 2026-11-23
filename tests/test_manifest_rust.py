"""Native manifest file validation, LAWA metadata, paths and exact export bytes."""
import json
from pathlib import Path
import shutil
import subprocess
import pytest
from riverfahrplan import manifest
from native_test_api import process
from test_passage_nodes_rust import fixtures
worker = fixtures.worker

def test_manifest_cli_missing_default_worker_preserves_output(tmp_path, monkeypatch, capsys):
    from riverfahrplan import cli
    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path))
    output = tmp_path / 'manifest.json'
    output.write_bytes(b'existing')
    assert manifest.main(['--output', str(output)]) == 1
    assert 'Rust-Worker fehlt' in capsys.readouterr().out
    assert output.read_bytes() == b'existing'
    with pytest.raises(SystemExit):manifest.main(['--output', str(output), '--backend', 'python'])
    assert output.read_bytes()==b'existing'

@pytest.mark.parametrize('corruption', ['schema', 'mode', 'entry_count', 'extra'])
def test_invalid_worker_requests(corruption, worker, tmp_path):
    payload = {'schema_version': 48, 'mode': 'build', 'case_dirs': [], 'base_dir': str(tmp_path), 'generator_version': '0.1.0'}
    if corruption == 'schema':
        payload['schema_version'] = 47
    if corruption == 'mode':
        payload['mode'] = 'invalid'
    if corruption == 'entry_count':
        payload['mode'] = 'entry'
    if corruption == 'extra':
        payload['extra'] = True
    result = subprocess.run([str(worker), '--manifest'], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0
