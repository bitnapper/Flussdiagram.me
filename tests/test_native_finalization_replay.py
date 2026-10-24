"""Replay finalization without rebuilding models or changing its source."""
import copy
import fcntl
import json

import pytest

from test_native_river_build import execute, worker, osmium, prepare
from test_native_global_publication import checked_site, snapshot
from test_native_website import configured


@pytest.fixture
def replay(worker, osmium, tmp_path):
    plan, source, _ = configured(tmp_path, osmium)
    checked_site(execute(worker, plan), source)
    target = tmp_path/'replay'
    plan = copy.deepcopy(plan)
    plan.update(finalize_from=str(source), river_ids=[], output_path=str(target))
    return plan, source, target


def test_replay_matches_site_and_never_changes_source(replay, worker):
    plan, source, target = replay
    before = snapshot(source)
    process = execute(worker, plan)
    assert process.returncode == 0, process.stderr
    report = json.loads(process.stdout)
    assert report == json.loads((target/'build-report.json').read_text())
    assert report['diagnostic_only'] and report['completed']
    assert not report['provenance']['input_identity_verified_against_source']
    assert report['provenance']['source_runtime'] == json.loads(before['build-report.json'])['runtime']
    assert snapshot(source) == before
    assert snapshot(target/'site') == snapshot(source/'site')
    assert (target/'.native-finalization-replay.json').exists()
    assert not (target/'.native-build.json').exists()
    assert 'preparing regional index' not in process.stderr
    assert 'processing river batches' not in process.stderr
    assert 'waterbody_parse completed' in process.stderr
    timing = json.loads(next(l.removeprefix('Rust: waterbody publication timing ')
        for l in process.stderr.splitlines() if l.startswith('Rust: waterbody publication timing ')))
    assert timing['waterbodies'] > 0 and timing['connections'] > 0
    assert all(timing[k] >= 0 for k in timing if k.endswith('_seconds'))
    (target/'rivers/Q1/river.json').write_text('independent copy')
    assert snapshot(source) == before


@pytest.mark.parametrize('damage', ['checksum', 'symlink', 'incomplete', 'counts', 'duplicate'])
def test_invalid_sources_fail_and_remove_new_output(replay, worker, damage):
    plan, source, target = replay
    if damage in ('checksum', 'symlink'):
        artifact = source/'rivers/Q1/river.json'
        if damage == 'checksum':
            artifact.write_text('damaged')
        else:
            saved = source/'saved.json'
            artifact.rename(saved)
            artifact.symlink_to(saved)
    else:
        report_path = source/'build-report.json'
        report = json.loads(report_path.read_text())
        if damage == 'incomplete': report['completed'] = False
        if damage == 'counts': report['dataset_counts']['nodes'] += 1
        if damage == 'duplicate': report['rivers'].append(report['rivers'][0])
        report_path.write_text(json.dumps(report))
    before = snapshot(source)
    process = execute(worker, plan)
    assert process.returncode != 0
    assert not target.exists()
    assert snapshot(source) == before


@pytest.mark.parametrize('destination', ['existing', 'nested', 'source'])
def test_destination_rejected_without_changes(replay, worker, destination):
    plan, source, target = replay
    if destination == 'existing':
        target.mkdir()
        (target/'keep').write_text('keep')
    elif destination == 'nested':
        target = source/'nested'
    else:
        target = source
    plan['output_path'] = str(target)
    before = snapshot(source)
    process = execute(worker, plan)
    assert process.returncode != 0
    assert snapshot(source) == before
    if destination == 'existing': assert (target/'keep').read_text() == 'keep'
    if destination == 'nested': assert not target.exists()


def test_locked_source_is_rejected(replay, worker):
    plan, source, target = replay
    with (source/'.native-build.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        process = execute(worker, plan)
    assert process.returncode != 0 and 'source is locked' in process.stderr
    assert not target.exists()


def test_source_bbox_is_preserved(worker, osmium, tmp_path):
    plan, source, _ = configured(tmp_path, osmium)
    plan['publication_bbox'] = [-180., -80., 180., 80.]
    checked_site(execute(worker, plan), source)
    target = tmp_path/'replay'
    plan.update(finalize_from=str(source), river_ids=[], output_path=str(target), publication_bbox=None)
    process = execute(worker, plan)
    assert process.returncode == 0, process.stderr
    assert snapshot(target/'site') == snapshot(source/'site')


def test_failed_and_deferred_rows_are_not_recomputed(replay, worker):
    plan, source, target = replay
    path = source/'build-report.json'
    report = json.loads(path.read_text())
    report['rivers'].extend([
        {'river_id': 'Q999', 'status': 'error', 'error': 'original failure'},
        {'river_id': 'Q998', 'status': 'deferred'},
        {'river_id': 'Q997', 'status': 'review_required'},
    ])
    path.write_text(json.dumps(report))
    process = execute(worker, plan)
    assert process.returncode == 2, process.stderr
    result = json.loads(process.stdout)
    assert result['completed'] and result['summary'] == {'requested': 4, 'rendered': 1, 'failed': 1}
    assert [r['status'] for r in result['rivers']] == ['ok', 'error', 'deferred', 'review_required']
    assert sorted(p.name for p in (target/'rivers').iterdir()) == ['Q1']
    assert snapshot(target/'site') == snapshot(source/'site')


def test_cli_prepares_executable_replay(replay, worker, osmium, tmp_path):
    plan, source, target = replay
    request = tmp_path/'plan.json'
    assert prepare.main(['--pbf-input', plan['paths'][0], '--finalize-from', str(source),
        '--output', str(target), '--plan', str(request), '--osmium-command', osmium]) == 0
    value = json.loads(request.read_text())
    assert value['river_ids'] == [] and value['website'] and value['waterbodies']
    process = execute(worker, value)
    assert process.returncode == 0, process.stderr
    assert snapshot(target/'site') == snapshot(source/'site')
