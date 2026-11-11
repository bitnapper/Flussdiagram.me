"""An unchanged complete build must stop before either PBF-import process."""
import json

import pytest

from test_native_river_build import worker, osmium, execute
from test_native_river_waterbodies import setup, checked_water
from test_website_refresh import build as website_assets


def test_unchanged_build_skips_both_imports_and_can_repeat(worker, osmium, tmp_path):
    plan, root, source = setup(tmp_path, osmium)
    checked_water(execute(worker, plan), root)
    assert (root / '.native-noop-state.json').is_file()
    plan['incremental'] = True
    # auto RAM budgets vary between runs even when all build inputs match.
    for mib in (18681, 17432, 20000):
        plan['retained_limit_bytes'] = mib * 1024**2
        process = execute(worker, plan)
        report = checked_water(process, root)
        assert report['cache']['whole_build_reused']
        assert report['cache']['rebuilt'] == 0
        assert report['timings']['import_seconds'] == 0
        assert report['timings']['finalization_import_seconds'] == 0
        assert 'PBF import started' not in process.stderr
        assert 'isolated models process started' not in process.stderr
        assert report['batches'] == []


@pytest.mark.parametrize('damage', ['river', 'water', 'receipt', 'report', 'options', 'file_limit', 'pbf'])
def test_changed_input_or_output_falls_back(worker, osmium, tmp_path, damage):
    plan, root, source = setup(tmp_path, osmium)
    checked_water(execute(worker, plan), root)
    plan['incremental'] = True
    if damage == 'river':
        path = root / 'rivers/Q1/river.svg'
        path.write_bytes(path.read_bytes().replace(b'<svg', b'<bad', 1))
    elif damage == 'water':
        (root / 'waterbodies/index.json').unlink()
    elif damage == 'receipt':
        (root / '.native-noop-state.json').write_text('{}')
    elif damage == 'report':
        (root / 'build-report.json').write_text('{}')
    elif damage == 'options':
        plan['svg_request']['stylesheet'] += '\n/* changed */'
    elif damage == 'file_limit':
        plan['file_limit_bytes'] += 1
    else:
        # Valid PBF with identical objects but changed header bytes.
        import subprocess
        new = tmp_path / 'changed.pbf'
        subprocess.run([osmium, 'cat', str(source), '--output-header=generator=changed', '-o', str(new)], check=True)
        new.replace(source)
    process = execute(worker, plan)
    report = checked_water(process, root)
    assert not report['cache'].get('whole_build_reused')
    assert 'PBF import started' in process.stderr


def test_failed_rivers_keep_error_status_when_reused(worker, osmium, tmp_path):
    plan, root, source = setup(tmp_path, osmium, case='no_success')
    process = execute(worker, plan)
    assert process.returncode == 2, process.stderr
    assert (root / '.native-noop-state.json').exists()
    plan['incremental'] = True
    cached = execute(worker, plan)
    assert cached.returncode == 2, cached.stderr
    report = json.loads(cached.stdout)
    assert report['cache']['whole_build_reused']
    assert report['cache']['reused'] == 0
    assert report['cache']['known_errors_reused'] == 1
    assert report['rivers'][0]['status'] == 'error'


def test_mixed_build_reuses_success_errors_and_new_review_baseline(worker, osmium, tmp_path):
    import os
    plan, root, source = setup(tmp_path, osmium)
    plan['river_ids'] = ['Q1', 'Q999', 'W10']
    plan['review'] = {'state_path': str(tmp_path / 'review.json'),
                      'decisions': {'W10': {'category': 'mapping', 'reason': 'manual review'}}}
    first = execute(worker, plan)
    assert first.returncode == 2, first.stderr
    original = json.loads(first.stdout)
    assert [r['status'] for r in original['rivers']] == ['ok', 'error', 'deferred']
    assert (root / '.native-noop-state.json').is_file(), first.stderr
    plan['incremental'] = True
    for _ in range(2):
        process = execute(worker, plan)
        assert process.returncode == 2, process.stderr
        cached = json.loads(process.stdout)
        assert cached['summary'] == original['summary']
        assert cached['cache']['reused'] == 1
        assert cached['cache']['known_errors_reused'] == 1
        assert cached['cache']['whole_build_reused']
        assert [r['status'] for r in cached['rivers']] == ['ok', 'error', 'deferred']
        assert cached['rivers'][1]['error'] == original['rivers'][1]['error']
        assert cached['rivers'][2]['review'] == original['rivers'][2]['review']
        assert 'PBF import started' not in process.stderr
    retry = execute(worker, plan, {**os.environ, 'RIVERFAHRPLAN_NATIVE_RETRY_ERRORS': '1'})
    assert retry.returncode == 2, retry.stderr
    retried = json.loads(retry.stdout)
    assert 'retrying 1 known river errors' in retry.stderr
    assert not retried['cache'].get('whole_build_reused')
    assert retried['cache']['reused'] == 1
    assert [r['status'] for r in retried['rivers']] == ['ok', 'error', 'deferred']
    # Changing an external review baseline must invalidate the early shortcut.
    review_path = tmp_path / 'review.json'
    state = json.loads(review_path.read_text())
    state['rivers']['W10']['data_fingerprint'] = 'different baseline'
    review_path.write_text(json.dumps(state))
    changed = execute(worker, plan)
    assert changed.returncode == 2, changed.stderr
    result = json.loads(changed.stdout)
    assert not result['cache'].get('whole_build_reused')
    assert result['rivers'][2]['status'] == 'review_required'


def test_native_website_can_refresh_without_touching_models(worker, osmium, tmp_path, website_assets):
    import re

    from riverfahrplan.web_assets import BUILD_TIME_MARKERS, read_legal_metadata
    from riverfahrplan.website_refresh import refresh
    plan, root, source = setup(tmp_path, osmium)
    assets = website_assets[2]
    plan['publication'] = True
    plan['svg_request']['plan_request']['embedded'] = True
    plan['website'] = {'assets_path': str(assets), 'site_url': 'https://flussdiagram.me/'}
    process = execute(worker, plan)
    assert process.returncode == 0, process.stderr
    legal_path = root / 'site/impressum.html'
    legal = legal_path.read_text()
    build_metadata = read_legal_metadata(legal_path)[BUILD_TIME_MARKERS]
    assert re.search(r'<time datetime="\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ">', build_metadata)
    assert source.name in legal
    plan['incremental'] = True
    reused = execute(worker, plan)
    assert reused.returncode == 0, reused.stderr
    assert json.loads(reused.stdout)['cache']['whole_build_reused']
    assert legal_path.read_text() == legal
    models = {p: p.read_bytes() for p in (root / 'rivers').rglob('*') if p.is_file()}
    diagrams = {p: p.read_bytes() for p in (root / 'site/rivers').rglob('*.svg')}
    refresh(root, [source], source=assets, osmium=osmium)
    assert not (root / '.native-noop-state.json').exists()
    assert all(p.read_bytes() == data for p, data in models.items())
    assert all(p.read_bytes() == data for p, data in diagrams.items())
    assert 'nicht im PBF-Header angegeben' in legal_path.read_text()
    assert read_legal_metadata(legal_path)[BUILD_TIME_MARKERS] == build_metadata
