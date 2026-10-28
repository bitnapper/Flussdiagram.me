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
    for _ in range(2):
        process = execute(worker, plan)
        report = checked_water(process, root)
        assert report['cache']['whole_build_reused']
        assert report['cache']['rebuilt'] == 0
        assert report['timings']['import_seconds'] == 0
        assert report['timings']['finalization_import_seconds'] == 0
        assert 'PBF import started' not in process.stderr
        assert 'isolated models process started' not in process.stderr
        assert report['batches'] == []


@pytest.mark.parametrize('damage', ['river', 'water', 'receipt', 'report', 'options', 'pbf'])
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


def test_failed_rivers_never_get_a_whole_build_receipt(worker, osmium, tmp_path):
    plan, root, source = setup(tmp_path, osmium, case='no_success')
    process = execute(worker, plan)
    assert process.returncode == 2, process.stderr
    assert not (root / '.native-noop-state.json').exists()


def test_native_website_can_refresh_without_touching_models(worker, osmium, tmp_path, website_assets):
    from riverfahrplan.website_refresh import refresh
    plan, root, source = setup(tmp_path, osmium)
    assets = website_assets[2]
    plan['publication'] = True
    plan['svg_request']['plan_request']['embedded'] = True
    plan['website'] = {'assets_path': str(assets), 'site_url': 'https://flussdiagram.me/'}
    process = execute(worker, plan)
    assert process.returncode == 0, process.stderr
    plan['incremental'] = True
    reused = execute(worker, plan)
    assert reused.returncode == 0, reused.stderr
    assert json.loads(reused.stdout)['cache']['whole_build_reused']
    models = {p: p.read_bytes() for p in (root / 'rivers').rglob('*') if p.is_file()}
    diagrams = {p: p.read_bytes() for p in (root / 'site/rivers').rglob('*.svg')}
    refresh(root, [source], source=assets, osmium=osmium)
    assert not (root / '.native-noop-state.json').exists()
    assert all(p.read_bytes() == data for p, data in models.items())
    assert all(p.read_bytes() == data for p, data in diagrams.items())
    assert 'nicht im PBF-Header angegeben' in (root / 'site/impressum.html').read_text()
