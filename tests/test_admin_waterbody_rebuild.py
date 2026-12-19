"""One-waterbody PBF preparation and exact snapshot publication."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from flussdiagramme import admin_rebuild as r
from flussdiagramme import admin_waterbody_rebuild as w
from flussdiagramme.admin_reports import AdminProject, entry_key
from flussdiagramme.admin_jobs import JobManager
from test_admin_rebuild import build, dataset, reference_generators, tree_hashes, river


@pytest.fixture
def reference_radial(monkeypatch):
    worker=os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND')
    if not worker:pytest.skip('Rust worker required')
    import flussdiagramme.admin_svg as svg
    original = svg.render_saved_waterbody
    def render(*args, **kwargs):
        kwargs.update(backend='rust', rust_command=worker)
        return original(*args, **kwargs)
    monkeypatch.setattr(svg, 'render_saved_waterbody', render)


def fresh_body(output):
    dataset(output, water=True)
    site = output / 'site'
    path = site / 'waterbodies/Q10/waterbody.json'
    model = json.loads(path.read_text())
    model.update(name='Frischer See', diagram=dict(kind='radial', primary_outflow_id='Q1', ports=[
        dict(river_id='Q1', name='Alt', direction='inflow', lon=10.2, lat=50.5, shore_order=0),
        dict(river_id='Q1', name='Alt', direction='outflow', lon=10.8, lat=50.5, shore_order=1)]))
    r.write_json(path, model)
    path = site / 'manifest.json'; manifest = json.loads(path.read_text())
    next(e for e in manifest['rivers'] if e.get('entity_kind') == 'waterbody')['name'] = 'Frischer See'
    r.write_json(path, manifest)
    path = site / 'catalogue.geojson'; catalogue = json.loads(path.read_text())
    next(f for f in catalogue['features'] if f['properties'].get('entity_kind') == 'waterbody')['properties']['name'] = 'Frischer See'
    r.write_json(path, catalogue)


@pytest.fixture
def prepared(build, tmp_path, reference_radial, request):
    if getattr(request, 'param', None) == 'shared':
        entry, feature = river(build / 'site', 'Q10', 'Gleiches QID, anderer Typ', 999, [[10,50],[11,51]])
        for name, key, value in [('manifest.json','rivers',entry), ('catalogue.geojson','features',feature)]:
            path = build / 'site' / name; data = json.loads(path.read_text())
            data[key].append(value); r.write_json(path,data)
    project = AdminProject(build)
    directory = tmp_path / 'water-preview'; directory.mkdir()
    output = directory / 'candidate'; fresh_body(output)
    command = tmp_path / 'worker'; command.write_text('fixture worker')
    runtime = tmp_path / 'runtime.json'; runtime.write_text('{}')
    pbf = tmp_path / 'region.pbf'; pbf.write_bytes(b'fixture')
    model = json.loads(project.artifact('waterbody:Q10', 'river_json').read_text())
    w.normalize(project, 'waterbody:Q10', output, model, w.objects(model), command)
    r.write_json(directory / 'rebuild.json', dict(schema_version=1, root=str(build), identity='waterbody:Q10',
        base=r.base_state(build), subject_files=w.source_state(project, 'waterbody:Q10'),
        inputs=r.input_state([pbf]), tools={str(command):r.digest(command), str(runtime):r.digest(runtime)},
        files={str(p.relative_to(output)):r.digest(p) for p in output.rglob('*') if p.is_file()}))
    return directory, command


@pytest.mark.parametrize('prepared', ['shared'], indirect=True)
def test_waterbody_publication_preserves_river_with_same_qid(build, prepared, reference_generators):
    directory, command = prepared
    before = tree_hashes(build / 'site/rivers/Q10')
    r.publish(build, directory, 'waterbody:Q10', command)
    assert tree_hashes(build / 'site/rivers/Q10') == before
    project = AdminProject(build)
    assert project.entries['Q10']['name'] == 'Gleiches QID, anderer Typ'
    assert project.entries['waterbody:Q10']['name'] == 'Frischer See'


def test_publish_changes_waterbody_but_preserves_all_river_models(build, prepared, reference_generators):
    directory, command = prepared
    r.write_json(build / 'waterbodies/.native-waterbodies-state.json', {'cached':True})
    public = {key:tree_hashes(build / 'site/rivers' / key) for key in ('Q1','Q2')}
    cache = tree_hashes(build / 'rivers')
    report = json.loads((build / 'build-report.json').read_text())
    update = r.publish(build, directory, 'waterbody:Q10', command)
    assert update['identity'] == 'waterbody:Q10'
    assert update['waterbodies'] == ['waterbody:Q10']
    assert {key:tree_hashes(build / 'site/rivers' / key) for key in ('Q1','Q2')} == public
    assert tree_hashes(build / 'rivers') == cache
    model = json.loads((build / 'site/waterbodies/Q10/waterbody.json').read_text())
    assert model['name'] == 'Frischer See'
    current = json.loads((build / 'build-report.json').read_text())
    assert current['rivers'] == report['rivers'] and current['summary'] == report['summary']
    assert not (build / '.native-noop-state.json').exists()
    assert not (build / 'waterbodies/.native-waterbodies-state.json').exists()
    assert 'Frischer See' in (build / 'site/rivers/Q10.html').read_text()
    assert not r.journal_path(build).exists()


def test_model_change_since_preview_blocks_adoption(build, prepared):
    directory, command = prepared
    path = build / 'site/waterbodies/Q10/waterbody.json'
    with path.open('a') as stream: stream.write(' ')
    with pytest.raises(ValueError, match='Wasserflächen-Daten'):
        r.publish(build, directory, 'waterbody:Q10', command)


def test_failed_waterbody_install_rolls_back_site_and_cache_state(build, prepared, reference_generators, monkeypatch):
    directory, command = prepared
    r.write_json(build / 'waterbodies/.native-waterbodies-state.json', {'cached':True})
    before = tree_hashes(build)
    replace = os.replace
    def fail(source, target):
        if '/new/build-report.json' in str(source): raise OSError('fixture install failure')
        return replace(source, target)
    monkeypatch.setattr(r.os, 'replace', fail)
    with pytest.raises(OSError): r.publish(build, directory, 'waterbody:Q10', command)
    assert tree_hashes(build) == before
    assert not r.journal_path(build).exists()


@pytest.mark.parametrize('change', ['qid', 'missing', 'unknown_connection', 'ambiguous', 'partial', 'failed_river'])
def test_normalize_rejects_ambiguous_or_unpublishable_results(build, tmp_path, reference_radial, change):
    project = AdminProject(build); output = tmp_path / 'candidate'; fresh_body(output)
    path = output / 'site/waterbodies/Q10/waterbody.json'; model = json.loads(path.read_text())
    if change == 'qid': model['wikidata_id'] = 'Q99'
    if change == 'missing': model['metadata']['osm_objects'][0]['osm_id'] = 999
    if change == 'unknown_connection': model['connections'].append(dict(river_id='Q99', name='New'))
    if change == 'failed_river':
        path_report = output / 'build-report.json'; report = json.loads(path_report.read_text())
        report['rivers'][0]['status'] = 'error'; r.write_json(path_report,report)
    r.write_json(path, model)
    if change == 'ambiguous':
        path = output / 'site/manifest.json'; manifest = json.loads(path.read_text())
        manifest['rivers'].append(deepcopy(manifest['rivers'][-1])); r.write_json(path, manifest)
    original = json.loads(project.artifact('waterbody:Q10', 'river_json').read_text())
    if change == 'partial':
        original['metadata']['osm_objects'].append(dict(object_type='way',osm_id=501,roles=['main']))
    with pytest.raises(ValueError): w.normalize(project, 'waterbody:Q10', output, original, w.objects(original), tmp_path / 'worker')


def test_normalization_preserves_existing_key_when_native_group_id_changes(build, tmp_path, reference_radial):
    project = AdminProject(build); output = tmp_path / 'candidate'; fresh_body(output)
    site = output / 'site'
    os.rename(site / 'waterbodies/Q10', site / 'waterbodies/W500')
    for name in ('Q10.geojson','Q10.svg'):
        os.rename(site / 'waterbodies/W500' / name, site / 'waterbodies/W500' / name.replace('Q10','W500'))
    path = site / 'manifest.json'; manifest = json.loads(path.read_text())
    entry = manifest['rivers'][-1]; entry['river_id']='W500'
    entry['artifacts']={k:v.replace('Q10','W500') for k,v in entry['artifacts'].items()}
    r.write_json(path, manifest)
    path = site / 'catalogue.geojson'; catalogue = json.loads(path.read_text())
    catalogue['features'][-1]['properties']['river_id']='W500'; r.write_json(path,catalogue)
    original = json.loads(project.artifact('waterbody:Q10','river_json').read_text())
    entry = w.normalize(project,'waterbody:Q10',output,original,w.objects(original),tmp_path/'worker')
    assert entry_key(entry) == 'waterbody:Q10'
    assert (site / 'waterbodies/Q10/Q10.svg').is_file()
    assert not (site / 'waterbodies/W500').exists()


def test_current_pbf_bounds_use_exact_referenced_objects(tmp_path, monkeypatch):
    calls=[]
    def extract(args, **kwargs):
        calls.append(args)
        Path(args[args.index('-o')+1]).write_text('<osm><node id="1" lat="54" lon="12"/><node id="2" lat="55" lon="13"/><way id="500"/></osm>')
    monkeypatch.setattr(w.subprocess,'run',extract)
    assert w.pbf_bounds([tmp_path/'source.pbf'],{('way',500)},tmp_path,'osmium') == [12,54,13,55]
    assert calls[0][-1] == 'w500'
    with pytest.raises(ValueError, match='fehlen'):
        w.pbf_bounds([tmp_path/'source.pbf'],{('relation',42)},tmp_path,'osmium')


def test_waterbody_action_uses_typed_identity_and_no_river_layout(build, tmp_path):
    pbf=tmp_path/'input.pbf';pbf.write_bytes(b'fixture')
    runtime=tmp_path/'runtime.json';runtime.write_text('{}')
    command=tmp_path/'worker';command.write_text('fixture')
    manager=JobManager(AdminProject(build),pbf_inputs=[pbf],runtime_config=runtime,rust_command=command)
    try:
        manager.validate('rebuild','waterbody:Q10',{})
        with pytest.raises(ValueError): manager.validate('rebuild','waterbody:Q10',{'layout':'wide'})
        with pytest.raises(ValueError): manager.validate('rebuild','waterbody:Q99',{})
    finally: manager.close()


@pytest.mark.skipif(not os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND') or not shutil.which('osmium'),
                    reason='installed native worker and osmium-tool required')
def test_real_waterbody_rebuild_and_publish(tmp_path):
    import runpy
    worker = Path(os.environ['FLUSSDIAGRAMME_TEST_RUST_COMMAND']).resolve()
    runtime = tmp_path / 'runtime.json'
    runpy.run_path(str(Path(__file__).parents[1] / 'scripts/create-native-runtime-config.py'))['create'](runtime)
    source, pbf, root = tmp_path / 'input.osm', tmp_path / 'input.osm.pbf', tmp_path / 'dist'
    def make_pbf(name, east):
        nodes = [(1,10,50.005),(2,10.005,50.005),(3,10.01,50.005),(4,10.015,50.005),
                 (11,10.004,50.004),(12,east,50.004),(13,east,50.006),(14,10.004,50.006)]
        xml = '<osm version="0.6">' + ''.join(
            f'<node id="{i}" version="1" lon="{lon}" lat="{lat}"/>' for i,lon,lat in nodes)
        xml += '<way id="100" version="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/>'
        xml += '<tag k="name" v="Fluss"/><tag k="waterway" v="river"/><tag k="wikidata" v="Q1"/></way>'
        xml += '<way id="500" version="1"><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="14"/><nd ref="11"/>'
        xml += f'<tag k="name" v="{name}"/><tag k="natural" v="water"/><tag k="water" v="lake"/><tag k="wikidata" v="Q10"/></way></osm>'
        source.write_text(xml)
        subprocess.run(['osmium','cat',str(source),'-o',str(pbf),'--overwrite'],check=True,timeout=30)
    make_pbf('Altsee',10.011)
    result = subprocess.run([str(worker),'--native-build','--runtime-config',str(runtime),
        '--pbf-input',str(pbf),'--all-rivers','--output',str(root),'--jobs','1','--batch-size','1',
        '--native-cache-mib','256','--areas','--waterbodies','--publication'],
        capture_output=True,text=True,timeout=120)
    assert result.returncode == 0, result.stderr
    # The integration fixture needs only the installed site's shell; font/image assets
    # are unrelated to PBF modelling and remain untouched by snapshot publication.
    for name in ('index.html','impressum.html','datenschutz.html'):
        (root / 'site' / name).write_text('<html><head><link rel="canonical" href="https://flussdiagram.me/"></head></html>')
    (root / 'site/app.css').write_text('/* fixture */')
    (root / 'site/favicon.svg').write_text('<svg/>')
    project = AdminProject(root)
    assert 'waterbody:Q10' in project.entries
    before = tree_hashes(root)
    untouched = tree_hashes(root / 'site/rivers/Q1')
    make_pbf('Neusee',10.012)
    directory = tmp_path / 'review'; directory.mkdir()
    with r.build_lock(root):
        r.rebuild(root,directory,'waterbody:Q10',[pbf],worker,runtime,budget='256')
    assert tree_hashes(root) == before
    model = json.loads((directory / 'waterbody.json').read_text())
    assert model['name'] == 'Neusee' and model['connections']
    r.publish(root,directory,'waterbody:Q10',worker)
    assert not (root / 'waterbodies/.native-waterbodies-state.json').exists()
    assert json.loads(project.artifact('waterbody:Q10','river_json').read_text())['name'] == 'Neusee'
    assert tree_hashes(root / 'site/rivers/Q1') == untouched
    feature = next(f for f in json.loads((root / 'site/catalogue.geojson').read_text())['features']
                   if f['properties'].get('entity_kind') == 'waterbody')
    assert feature['bbox'][2] == pytest.approx(10.012)
