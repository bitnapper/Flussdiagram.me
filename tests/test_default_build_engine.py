"""Default routing and failure before output mutation, without a native runtime."""
import sys

import pytest

from riverfahrplan import regional, regional_native_cli


def test_default_cli_dispatches_to_native_adapter(monkeypatch, tmp_path):
    observed = []
    def native(args, parser, argv):
        observed.append(args.build_engine)
        return 7
    def unexpected(*args, **kwargs):
        raise AssertionError("Python PBF/model path must not run")
    monkeypatch.setattr(regional_native_cli, 'run', native)
    monkeypatch.setattr(regional, 'load_pbf_dataset', unexpected)
    monkeypatch.setattr(regional, 'build_regional_site', unexpected)
    monkeypatch.setattr(sys, 'argv', ['regional', '--pbf-input', 'input.pbf',
                                    '--output', str(tmp_path/'output')])
    assert regional.main() == 7
    assert observed == ['rust']


@pytest.mark.parametrize('provided', [[], ['--rust-command', 'worker'],
                                      ['--runtime-config', 'runtime.json']])
def test_default_cli_missing_runtime_preserves_output(provided, monkeypatch, tmp_path, capsys):
    output = tmp_path/'output'
    output.mkdir()
    marker = output/'keep'
    marker.write_bytes(b'existing build')
    monkeypatch.setattr(sys, 'argv', ['regional', '--pbf-input', 'input.pbf',
                                    '--output', str(output), *provided])
    with pytest.raises(SystemExit) as error:
        regional.main()
    assert error.value.code == 2
    assert marker.read_bytes() == b'existing build'
    assert '--build-engine python' in capsys.readouterr().err
