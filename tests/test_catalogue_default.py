"""Input-aware defaults and worker discovery before catalogue work."""
from pathlib import Path
import json
import pytest
from flussdiagramme import catalogue_cli, cli, catalogue_rust

def test_missing_worker_before_files_and_with_correct_hint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', '')
    output = tmp_path / 'out.json'
    output.write_text('previous')
    with pytest.raises(SystemExit) as exc:
        catalogue_cli.main(['--pbf-input', 'absent.pbf', '--output', str(output)])
    assert exc.value.code == 2
    message = capsys.readouterr().err
    assert 'Rust-Worker fehlt' in message
    assert '--model-backend' not in message
    assert output.read_text() == 'previous'
