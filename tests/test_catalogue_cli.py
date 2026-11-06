"""Standalone backend selection: one import, atomic publication, explicit fallback."""
import json
from pathlib import Path

import pytest

from riverfahrplan import catalogue
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import OSMIUM_FILTER_EXPRESSIONS

FIXTURES=Path(__file__).parent/'fixtures'


@pytest.fixture(autouse=True)
def mock_worker_executable(tmp_path, monkeypatch):
    worker = tmp_path/'bin/worker'
    worker.parent.mkdir()
    worker.write_text('#!/bin/sh\nexit 0\n')
    worker.chmod(0o755)
    monkeypatch.setenv('PATH', str(worker.parent))


def test_python_default_and_explicit_fallback_need_no_rust(tmp_path,monkeypatch):
    import riverfahrplan.catalogue_rust as rust
    monkeypatch.setattr(rust,'write_pbf_rust_catalogue',lambda *a,**k:pytest.fail('native import called'))
    expected=OsmDataset();expected.merge_json(json.loads((FIXTURES/'simple_river.json').read_text()))
    for backend in ([],['--backend','python']):
        target=tmp_path/'catalogue.geojson'
        target.write_text('previous')
        assert catalogue.main(['--osm-input',str(FIXTURES/'simple_river.json'),
            '--output',str(target),*backend])==0
        assert json.loads(target.read_text())==catalogue.build_catalogue(expected)


def test_native_cli_uses_standalone_filters_manifest_and_region_without_python_import(tmp_path,monkeypatch,capsys):
    import riverfahrplan.catalogue_rust as rust
    monkeypatch.setattr(catalogue,'load_pbf_dataset',lambda *a,**k:pytest.fail('duplicate Python import'))
    dataset=OsmDataset();dataset.merge_json(json.loads((FIXTURES/'simple_river.json').read_text()))
    bbox=(9.9,49.9,10.1,50.1)
    expected=catalogue.build_catalogue(dataset,{'QTEST'},bbox)
    calls=[]
    def write(paths,path,**kwargs):
        calls.append((paths,kwargs))
        path.write_text(json.dumps(expected))
        return {'features':len(expected['features'])}
    monkeypatch.setattr(rust,'write_pbf_rust_catalogue',write)
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps({'rivers':[{'wikidata_id':'QTEST'}]}))
    target=tmp_path/'catalogue.geojson';target.write_text('previous')
    assert catalogue.main(['--backend','rust','--pbf-input','a.pbf','--pbf-input','b.pbf',
        '--rust-command','worker','--osmium-command','custom-osmium','--rust-timeout','9',
        '--manifest',str(manifest),'--region-bbox',','.join(map(str,bbox)),'--output',str(target)])==0
    assert len(calls)==1 and calls[0][0]==[Path('a.pbf'),Path('b.pbf')]
    options=calls[0][1]
    assert options['filters']==OSMIUM_FILTER_EXPRESSIONS
    assert options['region_bbox']==bbox and options['diagram_wikidata_ids']=={'QTEST'}
    assert options['osmium_command']=='custom-osmium' and options['timeout']==9
    assert json.loads(target.read_text())==expected
    assert 'unvollständige Geometrien' in capsys.readouterr().out
    assert not list(tmp_path.glob('catalogue-cli-*'))


@pytest.mark.parametrize('failure',['worker','invalid_json','invalid_schema','invalid_properties','wrong_count'])
def test_native_failure_preserves_output_and_never_reimports(tmp_path,monkeypatch,failure):
    import riverfahrplan.catalogue_rust as rust
    monkeypatch.setattr(catalogue,'load_pbf_dataset',lambda *a,**k:pytest.fail('automatic fallback'))
    def write(paths,path,**kwargs):
        if failure=='worker':
            path.write_text('partial')
            raise ValueError('native failure')
        content={'type':'FeatureCollection','schema_version':1,'features':[]}
        if failure=='invalid_schema': content=[]
        if failure=='invalid_properties': content['features']=[{'properties':{}}]
        path.write_text('not json' if failure=='invalid_json' else json.dumps(content))
        return {'features':1 if failure in {'wrong_count','invalid_properties'} else 0}
    monkeypatch.setattr(rust,'write_pbf_rust_catalogue',write)
    target=tmp_path/'catalogue.geojson';target.write_text('previous')
    assert catalogue.main(['--backend','rust','--pbf-input','a.pbf','--rust-command','worker',
        '--output',str(target)])==1
    assert target.read_text()=='previous'
    assert not list(tmp_path.glob('catalogue-cli-*'))


@pytest.mark.parametrize('arguments',[
    ['--backend','rust'],
    ['--backend','rust','--pbf-input','a.pbf','--osm-input','a.json','--rust-command','worker'],
    ['--backend','rust','--pbf-input','a.pbf','--rust-command','worker','--geometry-backend','compare'],
])
def test_unsupported_native_combinations_fail_before_import(tmp_path,monkeypatch,arguments):
    monkeypatch.setattr(catalogue,'load_pbf_dataset',lambda *a,**k:pytest.fail('import after invalid arguments'))
    target=tmp_path/'catalogue.geojson';target.write_text('previous')
    with pytest.raises(SystemExit) as error: catalogue.main([*arguments,'--output',str(target)])
    assert error.value.code==2 and target.read_text()=='previous'
