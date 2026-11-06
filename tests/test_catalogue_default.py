"""Input-aware defaults and worker discovery before catalogue work."""
from pathlib import Path
import json
import pytest
from riverfahrplan import catalogue_cli, cli, catalogue_rust, catalogue


@pytest.mark.parametrize('inputs,backend', [
    (['--pbf-input', 'a.pbf'], 'rust'),
    (['--osm-input', 'a.json'], 'python'),
    (['--osm-input', 'a.json', '--pbf-input', 'a.pbf'], 'python'),
])
def test_default_route(inputs, backend, tmp_path, monkeypatch):
    calls=[]
    empty={'type':'FeatureCollection','schema_version':1,'features':[]}
    (tmp_path/'a.json').write_text('{"elements":[]}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, 'resolve_rust_command', lambda *a,**kw: tmp_path/'worker')
    def native(paths, path, **kwargs):
        calls.append('rust');path.write_text(json.dumps(empty));return {'features':0}
    def python(dataset, path, *a, **kwargs):
        calls.append('python');return path, empty
    monkeypatch.setattr(catalogue_rust, 'write_pbf_rust_catalogue', native)
    monkeypatch.setattr(catalogue, 'write_catalogue', python)
    monkeypatch.setattr(catalogue, 'load_pbf_dataset', lambda *a: catalogue.OsmDataset())
    assert catalogue_cli.main([*inputs,'--output','out.json']) == 0
    assert calls == [backend]


def test_missing_worker_before_files_and_with_correct_hint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', '')
    output=tmp_path/'out.json';output.write_text('previous')
    with pytest.raises(SystemExit) as exc:
        catalogue_cli.main(['--pbf-input','absent.pbf','--output',str(output)])
    assert exc.value.code == 2
    message=capsys.readouterr().err
    assert '--backend python' in message
    assert '--model-backend' not in message
    assert output.read_text() == 'previous'


def test_explicit_python_pbf_needs_no_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, 'resolve_rust_command', lambda *a,**kw: pytest.fail('worker discovery'))
    monkeypatch.setattr(catalogue, 'load_pbf_dataset', lambda *a: catalogue.OsmDataset())
    assert catalogue_cli.main(['--backend','python','--pbf-input','a.pbf','--output',str(tmp_path/'out.json')]) == 0
