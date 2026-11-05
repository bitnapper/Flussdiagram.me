"""Native CLI default and deterministic executable discovery."""
from pathlib import Path
import sys
import pytest
from riverfahrplan import cli


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nexit 0\n')
    path.chmod(0o755)
    return path.resolve()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path/'bin'))
    return tmp_path


def test_native_default_and_explicit_backends():
    assert cli.make_parser().parse_args([]).model_backend == 'native'
    for backend in ('python', 'rust', 'compare', 'native'):
        assert cli.make_parser().parse_args(['--model-backend', backend]).model_backend == backend


def test_resolution_precedence(checkout):
    installed = executable(checkout/'bin/riverfahrplan-catalogue-geometry')
    assert cli.resolve_rust_command() == installed
    release = executable(checkout/'rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry')
    assert cli.resolve_rust_command() == release
    explicit = executable(checkout/'chosen-worker')
    assert cli.resolve_rust_command(explicit) == explicit


def test_explicit_command_name_on_path(checkout):
    expected = executable(checkout/'bin/custom-worker')
    assert cli.resolve_rust_command(Path('custom-worker')) == expected


def test_relative_path_resolved_before_worker_start(checkout, monkeypatch):
    expected = executable(checkout/'worker')
    monkeypatch.chdir(checkout)
    assert cli.resolve_rust_command(Path('worker')) == expected


def test_invalid_explicit_path_does_not_use_default(checkout):
    executable(checkout/'bin/riverfahrplan-catalogue-geometry')
    with pytest.raises(ValueError, match='nicht ausführbar'):
        cli.resolve_rust_command(checkout/'missing')


def test_non_executable_is_rejected(checkout):
    path = checkout/'worker'
    path.write_text('not executable')
    path.chmod(0o644)
    with pytest.raises(ValueError, match='nicht ausführbar'):
        cli.resolve_rust_command(path)


def test_missing_worker_fails_before_acquisition(checkout, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['riverfahrplan', '--osm-input', str(checkout/'absent.json')])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    message = capsys.readouterr().err
    assert 'Rust-Worker fehlt' in message
    assert '--model-backend python' in message
    assert not (checkout/'river.json').exists()


def test_help_does_not_require_worker(checkout, monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['riverfahrplan', '--help'])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 0


def test_default_raw_input_routes_to_native_publication(checkout, monkeypatch):
    from types import SimpleNamespace
    calls = []
    worker = executable(checkout/'bin/riverfahrplan-catalogue-geometry')
    dataset = object()
    def publish(identity, data, *args, **kwargs):
        assert data is dataset
        calls.append(kwargs['rust_command'])
        return SimpleNamespace(name='Test', wikidata_id=identity, main_length_km=1.0)
    monkeypatch.setitem(sys.modules, 'riverfahrplan.native_publication', SimpleNamespace(process_single=publish))
    monkeypatch.setitem(sys.modules, 'riverfahrplan.osm_acquisition', SimpleNamespace(
        load_dataset_file=lambda *a, **kw: dataset, load_osm_data=None, write_dataset_file=None))
    monkeypatch.setattr(sys, 'argv', ['riverfahrplan', 'QTEST', '--osm-input', 'fixture.json', '--quiet'])
    assert cli.main() == 0
    assert calls == [worker]
