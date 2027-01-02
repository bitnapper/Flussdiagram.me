"""Single-target rebuild orchestration and publication, without network services."""
from copy import deepcopy
import errno
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

from flussdiagramme import admin_rebuild as rebuild
from flussdiagramme.admin_jobs import JobManager
from flussdiagramme.admin_reports import AdminProject


def write(path, value):
    rebuild.write_json(path, value)


def river(site, ident, name, way, coordinates):
    directory = site / 'rivers' / ident
    model = {'river_id': ident, 'wikidata_id': ident if ident.startswith('Q') else None,
             'name': name, 'metadata': {'osm_objects': [{'object_type': 'way', 'osm_id': way, 'roles': ['main'], 'tags': {'name': name}}]}}
    feature = {'type': 'Feature', 'id': ident, 'bbox': [10, 50, 11, 51],
        'properties': {'river_id': ident, 'wikidata_id': model['wikidata_id'], 'name': name,
            'feature_type': 'waterway', 'osm_way_ids': [way], 'osm_relation_ids': [], 'diagram_available': True},
        'geometry': {'type': 'LineString', 'coordinates': coordinates}}
    write(directory / 'river.json', model)
    geo_feature = deepcopy(feature); geo_feature['properties'].update(feature_type='main_stem', coordinate_order='source_to_mouth')
    write(directory / f'{ident}.geojson', {'schema_version': 2, 'type': 'FeatureCollection', 'features': [geo_feature], 'bbox': feature['bbox']})
    (directory / f'{ident}.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" data-embedded="true"><title>{name}</title></svg>')
    return {'river_id': ident, 'wikidata_id': model['wikidata_id'], 'name': name, 'bbox': feature['bbox'],
        'osm_way_ids': [way], 'osm_relation_ids': [], 'lawa_ids': [], 'length_km': 1,
        'artifacts': {'river_json': f'rivers/{ident}/river.json', 'svg': f'rivers/{ident}/{ident}.svg', 'geojson': f'rivers/{ident}/{ident}.geojson'}}, feature


def waterbody(site, ids):
    model = {'river_id': 'Q10', 'wikidata_id': 'Q10', 'entity_kind': 'waterbody', 'name': 'Testsee',
        'waterbody_kind': 'lake', 'area_m2': 1000, 'connections': [{'river_id': i, 'name': i} for i in ids],
        'metadata': {'osm_objects': [{'object_type': 'way', 'osm_id': 500, 'roles': ['main'], 'tags': {'name': 'Testsee'}}]}}
    feature = {'type': 'Feature', 'id': 'Q10', 'bbox': [10.2, 50.2, 10.8, 50.8],
        'properties': {'river_id': 'Q10', 'wikidata_id': 'Q10', 'entity_kind': 'waterbody', 'feature_type': 'waterbody',
            'osm_way_ids': [500], 'osm_relation_ids': [], 'name': 'Testsee', 'diagram_available': True},
        'geometry': {'type': 'Polygon', 'coordinates': [[[10.2, 50.2], [10.8, 50.2], [10.8, 50.8], [10.2, 50.8], [10.2, 50.2]]]}}
    directory = site / 'waterbodies/Q10'
    write(directory / 'waterbody.json', model)
    write(directory / 'Q10.geojson', {'type': 'FeatureCollection', 'features': [feature], 'bbox': feature['bbox']})
    (directory / 'Q10.svg').write_text('<svg/>')
    return {'river_id': 'Q10', 'wikidata_id': 'Q10', 'name': 'Testsee', 'entity_kind': 'waterbody',
        'connected_river_ids': ids, 'bbox': feature['bbox'], 'osm_way_ids': [500], 'osm_relation_ids': [], 'lawa_ids': [],
        'artifacts': {'river_json': 'waterbodies/Q10/waterbody.json', 'geojson': 'waterbodies/Q10/Q10.geojson', 'svg': 'waterbodies/Q10/Q10.svg'}}, feature


def dataset(root, *, fresh=False, water=False):
    site = root / 'site'
    entries, features = [], []
    items = [('Q1', 'Neu' if fresh else 'Alt', 101 if fresh else 100, [[10, 50.5], [11, 50.5]])]
    if not fresh:
        items.append(('Q2', 'Unberührt', 200, [[10.5, 51], [10.5, 50]]))
    for ident, name, way, coords in items:
        entry, feature = river(site, ident, name, way, coords)
        entries.append(entry); features.append(feature)
    if water:
        entry, feature = waterbody(site, ['Q1'] if fresh else ['Q1', 'Q2'])
        entries.append(entry); features.append(feature)
    write(site / 'manifest.json', {'schema_version': 1, 'rivers': entries})
    write(site / 'catalogue.geojson', {'type': 'FeatureCollection', 'features': features, 'bbox': [10, 50, 11, 51]})
    report = {'schema_version': 127, 'completed': True, 'summary': {'requested': len(items), 'rendered': len(items), 'failed': 0},
        'rivers': [{'river_id': i[0], 'name': i[1], 'status': 'ok'} for i in items]}
    write(root / 'build-report.json', report)
    write(root / '.native-build.json', {'schema_version': 127})
    write(root / '.native-noop-state.json', {'cached': True})
    for ident, *_ in items:
        shutil.copytree(site / 'rivers' / ident, root / 'rivers' / ident)
        write(root / 'rivers' / ident / '.native-build-state.json', {'cached': True})
    for name in ('app.css', 'favicon.svg'):
        (site / name).write_text('/* test */' if name.endswith('css') else '<svg/>')
    for name in ('index.html', 'impressum.html', 'datenschutz.html'):
        (site / name).write_text('<html><head><link rel="canonical" href="https://flussdiagram.me/"></head></html>')
    (site / 'impressum.html').write_text('<html><!-- OSM_DATA_START -->Alter Exportstand<!-- OSM_DATA_END --></html>')
    return report


@pytest.fixture
def build(tmp_path):
    root = tmp_path / 'dist'; dataset(root, water=True)
    return root


@pytest.fixture
def preview(tmp_path, build):
    directory = tmp_path / 'preview'; directory.mkdir()
    dataset(directory / 'candidate', fresh=True, water=True)
    pbf = tmp_path / 'region.osm.pbf'; pbf.write_bytes(b'fixture input, not a real PBF')
    command = tmp_path / 'native-worker'; command.write_text('fixture worker')
    runtime = tmp_path / 'runtime.json'; runtime.write_text('{}')
    write(directory / 'rebuild.json', {'schema_version': 1, 'root': str(build), 'identity': 'Q1',
        'base': rebuild.base_state(build), 'inputs': rebuild.input_state([pbf]),
        'tools': {str(command): rebuild.digest(command), str(runtime): rebuild.digest(runtime)},
        'files': {str(p.relative_to(directory / 'candidate')): rebuild.digest(p)
                  for p in (directory / 'candidate').rglob('*') if p.is_file()}})
    return directory, command


@pytest.fixture
def reference_generators(monkeypatch):
    worker = os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND')
    if not worker: pytest.skip('Rust worker required')
    # Keep filesystem transaction tests on the real native generators.
    import flussdiagramme.catalogue_tiles as tiles
    import flussdiagramme.web_assets as web
    import flussdiagramme.connected_waterbodies as bodies
    for module, name in ((tiles, 'write_web_catalogue'), (web, 'build_object_index'), (web, 'build_seo_files'),
                         (bodies, 'write_waterbody_diagram')):
        original = getattr(module, name)
        def reference(*args, _original=original, **kwargs):
            for key in ('backend', 'html_backend', 'sitemap_backend'):
                if key in kwargs: kwargs[key] = 'rust'
            kwargs['rust_command'] = worker
            return _original(*args, **kwargs)
        monkeypatch.setattr(module, name, reference)


def tree_hashes(root):
    return {str(p.relative_to(root)): rebuild.digest(p) for p in root.rglob('*') if p.is_file() and not p.name.endswith('.lock')}


def test_prepare_does_not_mutate_hardlinked_source(build, preview, reference_generators):
    directory, command = preview
    before = tree_hashes(build)
    stage = build.parent / '.dist-admin-stage-test'; stage.mkdir()
    result = rebuild.prepare_snapshot(build, directory, stage, 'Q1', command)
    assert tree_hashes(build) == before
    assert result['waterbodies'] == ['waterbody:Q10']
    site = stage / 'new/site'
    model = json.loads((site / 'waterbodies/Q10/waterbody.json').read_text())
    assert {c['river_id'] for c in model['connections']} == {'Q1', 'Q2'}
    assert {p['river_id'] for p in model['diagram']['ports']} == {'Q1', 'Q2'}
    assert (site / 'rivers/Q2/river.json').read_bytes() == (build / 'site/rivers/Q2/river.json').read_bytes()
    index = json.loads((site / 'web-index.json').read_text())
    assert next(row[1] for row in index['rivers'] if row[0] == 'Q1') == 'Neu'
    assert 'Neu' in (site / 'rivers/Q1.html').read_text()
    assert not (stage / 'new/rivers/Q1/.native-build-state.json').exists()
    assert 'Teilaktualisierung' in (site / 'impressum.html').read_text()


def test_publish_updates_only_target_and_dependents(build, preview, reference_generators):
    directory, command = preview
    original = tree_hashes(build / 'site/rivers/Q2')
    update = rebuild.publish(build, directory, 'Q1', command)
    assert update['identity'] == 'Q1'
    assert tree_hashes(build / 'site/rivers/Q2') == original
    assert json.loads((build / 'site/rivers/Q1/river.json').read_text())['name'] == 'Neu'
    assert json.loads((build / 'rivers/Q1/river.json').read_text())['name'] == 'Neu'
    assert not (build / '.native-noop-state.json').exists()
    assert not rebuild.journal_path(build).exists()
    with pytest.raises(ValueError, match='Ausgangsbuild'):
        rebuild.publish(build, directory, 'Q1', command)


@pytest.mark.parametrize('changed', ['build', 'pbf', 'result', 'tool'])
def test_stale_preview_rejected_without_writes(build, preview, reference_generators, changed):
    directory, command = preview
    proof = json.loads((directory / 'rebuild.json').read_text())
    if changed == 'build': (build / 'build-report.json').write_text('{}')
    elif changed == 'pbf': Path(proof['inputs'][0][0]).write_bytes(b'updated PBF')
    elif changed == 'tool': command.write_text('updated worker')
    else: (directory / 'candidate/site/rivers/Q1/river.json').write_text('{}')
    before = tree_hashes(build)
    with pytest.raises(ValueError): rebuild.publish(build, directory, 'Q1', command)
    assert tree_hashes(build) == before


@pytest.mark.parametrize('failure', ['write', 'sync', 'replace'])
def test_json_write_failure_keeps_previous_journal(tmp_path, monkeypatch, failure):
    journal = rebuild.journal_path(tmp_path / 'dist')
    write(journal, {'phase': 'installing'})
    before = journal.read_bytes()

    def full(*args):
        raise OSError(errno.ENOSPC, 'No space left on device')

    def partial_write(value, stream, **kwargs):
        stream.write('{"phase":')
        full()

    if failure == 'write':
        monkeypatch.setattr(json, 'dump', partial_write)
    else:
        monkeypatch.setattr(os, 'fsync' if failure == 'sync' else 'replace', full)
    with pytest.raises(OSError, match='No space'):
        write(journal, {'phase': 'committed'})
    assert journal.read_bytes() == before
    assert list(tmp_path.iterdir()) == [journal]


def test_json_write_leaves_existing_temporary_hardlink_untouched(tmp_path):
    path = tmp_path / 'manifest.json'
    path.write_text('{"original":true}')
    other = tmp_path / 'manifest.json.tmp'
    os.link(path, other)
    write(path, {'new': True})
    assert other.read_text() == '{"original":true}'
    assert json.loads(path.read_text()) == {'new': True}


@pytest.mark.parametrize('phase', ['preparing', 'installing', 'committed'])
def test_publish_recovers_from_full_disk_at_journal_update(build, preview, reference_generators, monkeypatch, phase):
    directory, command = preview
    before = tree_hashes(build)
    with rebuild.build_lock(build, exclusive=True):
        siblings = set(build.parent.iterdir())
    journal = rebuild.journal_path(build)
    replace = os.replace

    def fail_journal(source, target):
        if Path(target) == journal and json.loads(Path(source).read_text())['phase'] == phase:
            raise OSError(errno.ENOSPC, 'No space left on device')
        return replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'replace', fail_journal)
        with pytest.raises(OSError, match='No space'):
            rebuild.publish(build, directory, 'Q1', command)
    assert tree_hashes(build) == before
    assert set(build.parent.iterdir()) == siblings
    assert rebuild.publish(build, directory, 'Q1', command)['identity'] == 'Q1'
    assert not journal.exists()


@pytest.mark.parametrize('failure', [1, 2, 3, 4])
def test_install_rolls_back_every_step(build, tmp_path, monkeypatch, failure):
    stage = tmp_path / '.dist-admin-stage-test'; (stage / 'new/site').mkdir(parents=True)
    (stage / 'new/site/new.txt').write_text('new')
    shutil.copytree(build / 'rivers/Q1', stage / 'new/rivers/Q1')
    write(stage / 'new/build-report.json', {'new': True})
    before = tree_hashes(build)
    replace = os.replace
    calls = 0
    def fail(source, target):
        nonlocal calls
        # Only inject on deployment moves, not on journal or rollback writes.
        if Path(target) in [build / 'site', build / 'rivers/Q1', build / 'build-report.json', stage / 'old/.native-noop-state.json']:
            calls += 1
            if calls == failure: raise OSError('injected install failure')
        return replace(source, target)
    monkeypatch.setattr(rebuild.os, 'replace', fail)
    with pytest.raises(OSError): rebuild.install(build, stage, 'Q1')
    assert tree_hashes(build) == before
    assert not rebuild.journal_path(build).exists()


def test_recovery_after_process_death_between_site_renames(build, tmp_path):
    stage = tmp_path / '.dist-admin-stage-dead'; (stage / 'old').mkdir(parents=True)
    before = tree_hashes(build)
    targets = ['site', 'rivers/Q1', 'build-report.json', '.native-noop-state.json']
    write(rebuild.journal_path(build), dict(root=str(build), stage=str(stage), identity='Q1',
        targets=targets, original=targets, phase='installing'))
    os.replace(build / 'site', stage / 'old/site')
    assert not (build / 'site').exists()
    with rebuild.build_lock(build, exclusive=True): rebuild.recover(build)
    assert tree_hashes(build) == before


def test_publish_refuses_active_native_build(build, preview, reference_generators):
    directory, command = preview
    with (build / '.native-build.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match='gerade verwendet'): rebuild.publish(build, directory, 'Q1', command)


def test_unsafe_site_symlink_does_not_get_copied(build, preview, tmp_path, reference_generators):
    directory, command = preview
    secret = tmp_path / 'secret'; secret.write_text('private')
    (build / 'site/escape').symlink_to(secret)
    with pytest.raises(ValueError, match='Symlink'): rebuild.publish(build, directory, 'Q1', command)
    assert secret.read_text() == 'private'
    assert not rebuild.journal_path(build).exists()


def test_native_rebuild_command_subprocess_and_proof(build, preview, tmp_path):
    directory, _ = preview
    fixture = directory / 'candidate'
    worker = tmp_path / 'worker.py'
    worker.write_text('#!' + sys.executable + '\n' +
        'import sys,json,shutil\nfrom pathlib import Path\n' +
        'args=sys.argv[1:]; out=Path(args[args.index("--output")+1])\n' +
        f'shutil.copytree({str(fixture)!r},out)\n' +
        'print((out/"build-report.json").read_text())\n')
    worker.chmod(0o755)
    runtime = tmp_path / 'runtime'; runtime.write_text('{}')
    pbf = tmp_path / 'local.osm.pbf'; pbf.write_bytes(b'fixture, not a PBF')
    target = tmp_path / 'job'; target.mkdir()
    before = tree_hashes(build)
    rebuild.rebuild(build, target, 'Q1', [pbf], worker, runtime, budget='64')
    assert tree_hashes(build) == before
    assert 'Neu' in (target / 'preview.svg').read_text()
    proof = json.loads((target / 'rebuild.json').read_text())
    assert proof['identity'] == 'Q1' and proof['inputs'][0][0] == str(pbf)
    assert proof['files']['site/rivers/Q1/river.json'] == rebuild.digest(target / 'candidate/site/rivers/Q1/river.json')


def test_job_validation_requires_successful_rebuild(build, tmp_path):
    project = AdminProject(build)
    with pytest.raises(ValueError):
        # Missing startup configuration disables rebuilds, even for known rivers.
        manager = JobManager(project)
        try: manager.validate('rebuild', 'Q1', {})
        finally: manager.close()
    command = tmp_path / 'worker'; command.write_text('worker')
    runtime = tmp_path / 'runtime'; runtime.write_text('{}')
    pbf = tmp_path / 'test.pbf'; pbf.write_bytes(b'pbf')
    manager = JobManager(project, rust_command=command, pbf_inputs=[pbf], runtime_config=runtime)
    try:
        assert manager.rebuild_enabled
        manager.validate('rebuild', 'Q1', {})
        for ident in ('Q10', 'Q999'):
            with pytest.raises(ValueError): manager.validate('rebuild', ident, {})
        with pytest.raises(ValueError): manager.validate('publish', 'Q1', {'source_job': 'a' * 32})
    finally: manager.close()


@pytest.mark.skipif(not os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND') or not shutil.which('osmium'),
                    reason='installed native worker and osmium-tool required')
def test_real_pbf_rebuild_and_publish_keeps_second_river(tmp_path):
    """Run on the existing Rust CI matrix, with a real PBF and native serializers."""
    import runpy
    import subprocess
    from flussdiagramme.resources import default_web_dir
    worker = Path(os.environ['FLUSSDIAGRAMME_TEST_RUST_COMMAND']).resolve()
    runtime = tmp_path / 'runtime.json'
    create = runpy.run_path(str(Path(__file__).parents[1] / 'scripts/create-native-runtime-config.py'))['create']
    create(runtime)
    source, pbf, root = tmp_path / 'input.osm', tmp_path / 'input.osm.pbf', tmp_path / 'native-dist'
    def make_pbf(name):
        source.write_text('<osm version="0.6">'
            '<node id="1" version="1" lon="10" lat="50"/>'
            '<node id="2" version="1" lon="10.01" lat="50.01"/>'
            '<node id="3" version="1" lon="10.02" lat="50.02"/>'
            '<way id="10" version="1"><nd ref="1"/><nd ref="2"/>'
            f'<tag k="name" v="{name}"/><tag k="waterway" v="river"/><tag k="wikidata" v="Q1"/></way>'
            '<way id="20" version="1"><nd ref="2"/><nd ref="3"/>'
            '<tag k="name" v="Unberuehrt"/><tag k="waterway" v="river"/><tag k="wikidata" v="Q2"/></way></osm>')
        subprocess.run(['osmium', 'cat', str(source), '-o', str(pbf), '--overwrite'], check=True, timeout=30)
    make_pbf('Alt')
    result = subprocess.run([str(worker), '--native-build', '--runtime-config', str(runtime),
        '--pbf-input', str(pbf), '--river-id', 'Q1', '--river-id', 'Q2', '--output', str(root),
        '--jobs', '1', '--batch-size', '1', '--native-cache-mib', '256', '--areas', '--waterbodies',
        '--website', '--web-assets', str(default_web_dir())], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    untouched = tree_hashes(root / 'site/rivers/Q2')
    make_pbf('Neu')
    directory = tmp_path / 'review'; directory.mkdir()
    with rebuild.build_lock(root):
        rebuild.rebuild(root, directory, 'Q1', [pbf], worker, runtime, budget='256')
    assert json.loads((root / 'site/rivers/Q1/river.json').read_text())['name'] == 'Alt'
    rebuild.publish(root, directory, 'Q1', worker)
    assert json.loads((root / 'site/rivers/Q1/river.json').read_text())['name'] == 'Neu'
    assert tree_hashes(root / 'site/rivers/Q2') == untouched
    assert next(e['name'] for e in json.loads((root / 'site/manifest.json').read_text())['rivers']
                if (e.get('river_id') or e.get('wikidata_id')) == 'Q1') == 'Neu'


def test_publish_job_marks_preview_as_applied(build, tmp_path, monkeypatch):
    import time
    worker = tmp_path / 'worker'; worker.write_text('worker')
    project = AdminProject(build)
    manager = JobManager(project, rust_command=worker)
    source_id = 'a' * 32
    (manager.directory / source_id).mkdir()
    write(manager.directory / source_id / 'rebuild.json', {})
    manager.jobs[source_id] = dict(id=source_id, action='rebuild', identity='Q1', status='completed', options={})
    def command(job):
        script = ('import json; from pathlib import Path; '
                  f'p=Path({str(build / "build-report.json")!r}); data=json.loads(p.read_text()); '
                  f'data["admin_updates"]=[{{"preview_job":{source_id!r},"published":"now"}}]; '
                  'p.write_text(json.dumps(data))')
        return [sys.executable, '-c', script]
    monkeypatch.setattr(manager, 'command', command)
    try:
        job = manager.submit('publish', 'Q1', {'source_job': source_id})
        deadline = time.monotonic() + 5
        while not manager.jobs[job['id']].get('finished') and time.monotonic() < deadline:
            time.sleep(.01)
        assert manager.jobs[job['id']]['status'] == 'completed'
        assert manager.jobs[source_id]['published'] == 'now'
        assert next(j for j in manager.listing() if j['id'] == source_id)['can_publish'] is False
    finally: manager.close()


def test_console_recovers_missing_site_before_loading_project(build, tmp_path, monkeypatch):
    from flussdiagramme import admin_console
    stage = tmp_path / '.dist-admin-stage-dead'; (stage / 'old').mkdir(parents=True)
    targets = ['site', 'rivers/Q1', 'build-report.json', '.native-noop-state.json']
    write(rebuild.journal_path(build), dict(root=str(build), stage=str(stage), identity='Q1',
        targets=targets, original=targets, phase='installing'))
    os.replace(build / 'site', stage / 'old/site')
    def stop(*_, **__): raise KeyboardInterrupt
    monkeypatch.setattr(admin_console, 'AdminServer', stop)
    monkeypatch.chdir(tmp_path)
    admin_console.main(['--output', str(build), '--no-browser'])
    assert (build / 'site/manifest.json').is_file()
    assert not rebuild.journal_path(build).exists()


def test_recovery_rejects_journal_outside_reserved_stage(build, tmp_path):
    secret = tmp_path / 'unrelated'; secret.mkdir(); (secret / 'keep').write_text('keep')
    targets = ['site', 'rivers/Q1', 'build-report.json', '.native-noop-state.json']
    write(rebuild.journal_path(build), dict(root=str(build), stage=str(secret), identity='Q1',
        targets=targets, original=targets, phase='installing'))
    with pytest.raises(ValueError): rebuild.recover(build)
    assert (secret / 'keep').read_text() == 'keep'


def test_removing_only_target_connection_keeps_other_lake_connections(build, preview, reference_generators):
    directory, command = preview
    manifest = json.loads((directory / 'candidate/site/manifest.json').read_text())
    manifest['rivers'] = [e for e in manifest['rivers'] if e.get('entity_kind') != 'waterbody']
    write(directory / 'candidate/site/manifest.json', manifest)
    stage = build.parent / '.dist-admin-stage-test'; stage.mkdir()
    rebuild.prepare_snapshot(build, directory, stage, 'Q1', command)
    model = json.loads((stage / 'new/site/waterbodies/Q10/waterbody.json').read_text())
    assert [c['river_id'] for c in model['connections']] == ['Q2']
    assert all(p['river_id'] == 'Q2' for p in model['diagram']['ports'])


def test_failed_river_without_old_artifacts_can_be_published(build, preview, reference_generators):
    directory, command = preview
    manifest = json.loads((build / 'site/manifest.json').read_text())
    manifest['rivers'] = [e for e in manifest['rivers'] if (e.get('river_id') or e.get('wikidata_id')) != 'Q1']
    write(build / 'site/manifest.json', manifest)
    shutil.rmtree(build / 'site/rivers/Q1'); shutil.rmtree(build / 'rivers/Q1')
    report = json.loads((build / 'build-report.json').read_text())
    report['rivers'][0].update(status='error', error={'message': 'No main-river edges were found'})
    write(build / 'build-report.json', report)
    proof = json.loads((directory / 'rebuild.json').read_text()); proof['base'] = rebuild.base_state(build)
    write(directory / 'rebuild.json', proof)
    rebuild.publish(build, directory, 'Q1', command)
    assert json.loads((build / 'site/rivers/Q1/river.json').read_text())['name'] == 'Neu'
    assert json.loads((build / 'build-report.json').read_text())['summary']['failed'] == 0


def test_pbf_change_while_preparing_snapshot_cancels_install(build, preview, reference_generators, monkeypatch):
    directory, command = preview
    proof = json.loads((directory / 'rebuild.json').read_text())
    original = rebuild.prepare_snapshot
    before = tree_hashes(build)
    def prepare(*args):
        result = original(*args)
        Path(proof['inputs'][0][0]).write_bytes(b'PBF changed while generators were running')
        return result
    monkeypatch.setattr(rebuild, 'prepare_snapshot', prepare)
    with pytest.raises(ValueError, match='PBF seit der Vorschau geändert'):
        rebuild.publish(build, directory, 'Q1', command)
    assert tree_hashes(build) == before
    assert not rebuild.journal_path(build).exists()


def test_snapshot_preserves_custom_origin_with_reordered_html_attributes(build, preview, reference_generators):
    directory, command = preview
    (build / 'site/index.html').write_text("<html><link href='https://example.org/water/' rel='alternate canonical'></html>")
    stage = build.parent / '.dist-admin-stage-test'; stage.mkdir()
    rebuild.prepare_snapshot(build, directory, stage, 'Q1', command)
    assert 'https://example.org/water/rivers/Q1.html' in (stage / 'new/site/rivers/Q1.html').read_text()


def test_restart_reconciles_committed_publish_with_interrupted_job(build, tmp_path):
    source_id, publish_id = 'a' * 32, 'b' * 32
    state = tmp_path / 'state'; state.mkdir()
    (state / source_id).mkdir(); (state / publish_id).mkdir()
    write(state / source_id / 'rebuild.json', {})
    jobs = [dict(id=source_id, action='rebuild', identity='Q1', status='completed', options={}),
            dict(id=publish_id, action='publish', identity='Q1', status='running', options={'source_job': source_id})]
    write(state / 'jobs.json', {'schema_version': 1, 'build': str(build), 'jobs': jobs})
    report = json.loads((build / 'build-report.json').read_text())
    report['admin_updates'] = [{'preview_job': source_id, 'published': 'now'}]
    write(build / 'build-report.json', report)
    manager = JobManager(AdminProject(build), state)
    try:
        assert manager.jobs[source_id]['published'] == 'now'
        assert manager.jobs[publish_id]['status'] == 'completed'
        assert manager.listing()[0]['can_publish'] is False
    finally: manager.close()


def test_rebuild_refuses_way_moving_to_another_river(build, preview):
    directory, command = preview
    path = build / 'site/manifest.json'
    manifest = json.loads(path.read_text())
    manifest['rivers'].append({'river_id': 'W101', 'osm_way_ids': [101]})
    write(path, manifest)
    proof = json.loads((directory / 'rebuild.json').read_text())
    proof['base'] = rebuild.base_state(build)
    write(directory / 'rebuild.json', proof)
    before = tree_hashes(build)
    with pytest.raises(ValueError, match='Q1 und W101.*make incremental'):
        rebuild.publish(build, directory, 'Q1', command)
    assert tree_hashes(build) == before
    assert not rebuild.journal_path(build).exists()


def test_single_rebuild_detects_split_and_ignores_waterbody_identity():
    old = {'rivers': [{'river_id': 'W1', 'osm_way_ids': [1, 2]}]}
    fresh = {'river_id': 'W1', 'osm_way_ids': [1]}
    props = {'river_id': 'R2', 'osm_way_ids': [2]}
    catalogue = {'features': [{'properties': props}]}
    with pytest.raises(ValueError, match='W1 und R2'):
        rebuild.check_river_identity('W1', fresh, old, catalogue)
    props['entity_kind'] = 'waterbody'
    rebuild.check_river_identity('W1', fresh, old, catalogue)


def test_publish_preserves_compressed_site(build, preview, reference_generators):
    directory, command = preview
    site = build / 'site'
    manifest = rebuild.read_json(site / 'manifest.json')
    lake = site / 'waterbodies/Q10/waterbody.json'
    write(lake, dict(rebuild.read_json(lake), diagram={}))
    for entry in manifest['rivers']:
        rebuild.bundle_preview(site, entry, compressed=True)
    write(site / 'manifest.json', manifest)
    proof = rebuild.read_json(directory / 'rebuild.json')
    write(directory / 'rebuild.json', dict(proof, base=rebuild.base_state(build)))
    rebuild.publish(build, directory, 'Q1', command)
    detail = site / 'rivers/Q1/river.json.gz'
    assert detail.samefile(build / 'rivers/Q1/river.json.gz')
    assert rebuild.read_json(detail)['name'] == 'Neu'
    assert not detail.with_suffix('').exists()
    assert rebuild.read_json(site / 'waterbodies/Q10/waterbody.json.gz')['diagram']['center']
    tiles = rebuild.read_json(site / 'web-index.json')['tiles']
    assert tiles and all(name.endswith('.geojson.gz') for _, _, name in tiles)
