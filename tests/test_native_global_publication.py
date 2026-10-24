"""Direct native site data matches independent Python publication contracts."""
import hashlib
import json
import os
import shutil

import pytest

from riverfahrplan import connected_waterbodies as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.catalogue_tiles import write_web_catalogue
from riverfahrplan.manifest import build_manifest_python
from riverfahrplan.pbf import load_pbf_dataset
from riverfahrplan.worker_session import RustWorkerSession
from test_native_river_waterbodies import setup, CASES
from test_native_river_build import worker, osmium, prepare, execute, checked

STATE = '.native-publication-state.json'


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and p.name != STATE}


def enabled(tmp_path, osmium, case='base', identity='Q1'):
    plan, root, source = setup(tmp_path, osmium, case, identity)
    plan['publication'] = True
    plan['svg_request']['plan_request']['embedded'] = True
    return plan, root, source


def checked_site(process, root, code=0):
    assert process.returncode == code, process.stderr
    result = json.loads(process.stdout)
    assert result == json.loads((root/'build-report.json').read_text())
    assert result['completed'] and all(v == 0 for v in result['retained_after'].values())
    assert result['publication']['enabled']
    for ack in result['publication']['files']:
        content = (root/ack['path']).read_bytes()
        assert len(content) == ack['bytes']
        assert hashlib.sha256(content).hexdigest() == ack['sha256']
    return result


def reference(plan, root, source, result, baseline, osmium):
    successful = sorted(r['river_id'] for r in result['rivers'] if r['status'] == 'ok')
    directories = []
    baseline.mkdir()
    for identity in successful:
        directory = baseline/'rivers'/identity
        directory.mkdir(parents=True)
        for old, new in [('river.json', 'river.json'), ('river.svg', f'{identity}.svg'),
                         ('river.geojson', f'{identity}.geojson')]:
            shutil.copyfile(root/'rivers'/identity/old, directory/new)
        directories.append(directory)
    manifest = build_manifest_python(directories, baseline)
    dataset = load_pbf_dataset(source, osmium, plan['filters'])
    catalogue = build_catalogue(dataset, successful)
    if plan['waterbodies']:
        prepared = water.prepare_waterbodies_python(dataset, catalogue, successful)
        water._publish_prepared_waterbodies_reference(prepared, catalogue, manifest, baseline)
    for name, value in [('manifest.json', manifest), ('catalogue.geojson', catalogue)]:
        (baseline/name).write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'))+'\n')
    write_web_catalogue(catalogue, manifest, baseline)
    return snapshot(baseline)


@pytest.mark.parametrize('case', [c for c in CASES if c != 'nonfinite'])
@pytest.mark.parametrize('identity', ['Q1', 'R1000', 'W10'])
def test_all_site_bytes_match_independent_python(case, identity, worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium, case, identity)
    result = checked_site(execute(worker, plan), root, 2 if case == 'no_success' else 0)
    expected = reference(plan, root, source, result, tmp_path/'reference', osmium)
    assert snapshot(root/'site') == expected


@pytest.fixture
def built(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    result = checked_site(execute(worker, plan), root)
    plan['incremental'] = True
    return plan, root, result


def test_hit_skips_models_and_all_publication(built, worker):
    plan, root, initial = built
    before = snapshot(root/'site')
    result = checked_site(execute(worker, plan), root)
    assert result['cache']['reused'] == 1 and result['batches'] == []
    assert result['waterbodies']['cache_status'] == 'reused'
    assert result['publication']['cache_status'] == 'reused'
    assert result['publication']['phase_seconds'] == {}
    assert result['publication']['estimated_plan_bytes'] == 0
    assert snapshot(root/'site') == before


@pytest.mark.parametrize('damage', ['manifest', 'catalogue', 'index', 'tile', 'missing', 'state', 'extra', 'symlink'])
def test_damage_rebuilds_only_site(built, worker, tmp_path, damage):
    plan, root, initial = built
    before = snapshot(root/'site')
    targets = {'manifest': root/'site/manifest.json', 'catalogue': root/'site/catalogue.geojson',
               'index': root/'site/web-index.json', 'state': root/'site'/STATE,
               'extra': root/'site/extra'}
    target = targets.get(damage) or next((root/'site/catalogue-tiles').glob('*.geojson'))
    if damage == 'missing':
        target.unlink()
    elif damage == 'symlink':
        outside = tmp_path/'outside'; outside.write_text('original')
        target.unlink(); target.symlink_to(outside)
    else:
        target.write_text('invalid')
    result = checked_site(execute(worker, plan), root)
    assert result['cache']['reused'] == 1 and result['batches'] == []
    assert result['waterbodies']['cache_status'] == 'reused'
    assert result['publication']['cache_status'] == 'published'
    assert snapshot(root/'site') == before
    if damage == 'symlink':
        assert outside.read_text() == 'original'


@pytest.mark.parametrize('installed', [False, True])
def test_snapshot_journal_recovers(built, worker, installed):
    plan, root, initial = built
    backup = root/'.native-site-backup'
    before = snapshot(root/'site')
    if installed:
        shutil.copytree(root/'site', backup)
    else:
        (root/'site').rename(backup)
    result = checked_site(execute(worker, plan), root)
    assert result['publication']['cache_status'] == 'reused'
    assert not backup.exists() and snapshot(root/'site') == before


@pytest.mark.parametrize('kind', ['site', '.native-site-backup'])
def test_directory_symlinks_cannot_write_through(built, worker, tmp_path, kind):
    plan, root, initial = built
    outside = tmp_path/'outside'; outside.mkdir(); (outside/'keep').write_text('original')
    target = root/kind
    if target.exists(): shutil.rmtree(target)
    target.symlink_to(outside, target_is_directory=True)
    assert execute(worker, plan).returncode == 1
    assert snapshot(outside) == {'keep': b'original'}


def test_selection_and_waterbody_flag_replace_snapshot(built, worker):
    plan, root, initial = built
    plan['waterbodies'] = False
    result = checked_site(execute(worker, plan), root)
    assert result['cache']['reused'] == 1 and result['batches'] == []
    assert result['publication']['waterbodies'] == 0
    assert not (root/'site/waterbodies').exists() and (root/'waterbodies').exists()
    plan['river_ids'] = ['Q999']
    result = checked_site(execute(worker, plan), root, 2)
    assert result['publication']['rivers'] == 0
    assert json.loads((root/'site/manifest.json').read_text())['rivers'] == []
    features = json.loads((root/'site/catalogue.geojson').read_text())['features']
    assert features and not any(f['properties']['diagram_available'] for f in features)
    assert not (root/'site/rivers').exists() and (root/'rivers/Q1').exists()


def test_first_enable_reuses_embedded_river_files(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    plan.update(publication=False, waterbodies=False)
    assert checked(execute(worker, plan), root)['publication'] == {'enabled': False}
    plan.update(publication=True, incremental=True)
    result = checked_site(execute(worker, plan), root)
    assert result['cache']['reused'] == 1 and result['batches'] == []


def test_embedded_validation_precedes_output(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    plan['svg_request']['plan_request']['embedded'] = False
    result = execute(worker, plan)
    assert result.returncode == 1 and 'requires embedded' in result.stderr
    assert not root.exists()


def test_partial_selection_publishes_only_successes(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    plan['river_ids'].append('Q999')
    result = checked_site(execute(worker, plan), root, 2)
    assert result['publication']['rivers'] == 1
    assert not (root/'site/rivers/Q999').exists()
    assert len(json.loads((root/'site/manifest.json').read_text())['rivers']) == 2


def test_shared_budget_failure_preserves_previous_site(built, worker, osmium):
    plan, root, initial = built
    with RustWorkerSession(worker) as session:
        session.import_pbf('region', plan['paths'], osmium_command=osmium,
                           filters=plan['filters'], preserve_tag_order=True)
        session.dataset_regional_index('region'); stats = session.stats()
    held = sum(stats[k] for k in ('retained_json_bytes', 'retained_dataset_estimated_bytes',
                                  'retained_regional_index_estimated_bytes', 'retained_area_index_estimated_bytes'))
    # The regional index is needed for preparation, but released before publication.
    publication_held = held - stats['retained_regional_index_estimated_bytes']
    plan['retained_limit_bytes'] = max(held, publication_held + initial['publication']['estimated_plan_bytes']//2)
    assert plan['retained_limit_bytes'] < publication_held + initial['publication']['estimated_plan_bytes']
    assert checked_site(execute(worker, plan), root)['publication']['cache_status'] == 'reused'
    (root/'site/web-index.json').write_text('broken')
    before = snapshot(root/'site'); state = (root/'site'/STATE).read_bytes()
    failed = execute(worker, plan)
    assert failed.returncode == 1 and 'retained publication plan byte estimate limit exceeded' in failed.stderr
    assert snapshot(root/'site') == before and (root/'site'/STATE).read_bytes() == state
    assert not json.loads((root/'build-report.json').read_text())['completed']
    assert (root/'rivers/Q1/.native-build-state.json').exists()


def test_native_publication_does_not_invoke_python(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    guards = tmp_path/'guards'; guards.mkdir(); marker = tmp_path/'called'
    for name in ('python', 'python3', 'python3.12'):
        path = guards/name
        path.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); path.chmod(0o755)
    checked_site(execute(worker, plan, {**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}), root)
    assert not marker.exists()


def test_legacy_plan_and_preparation_flag(worker, osmium, tmp_path):
    plan, root, source = enabled(tmp_path, osmium)
    plan.pop('publication'); plan['waterbodies'] = False
    assert checked(execute(worker, plan), root)['publication'] == {'enabled': False}
    path = tmp_path/'plan.json'
    prepare.main(['--pbf-input', str(source), '--river-id', 'Q1', '--output', str(root),
                  '--plan', str(path), '--publication', '--osmium-command', osmium])
    value = json.loads(path.read_text())
    assert value['publication'] and value['svg_request']['plan_request']['embedded']
