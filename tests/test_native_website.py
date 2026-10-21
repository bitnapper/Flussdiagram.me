"""Full native website publication has byte parity and one recoverable snapshot."""
import json
import shutil
from pathlib import Path

import pytest

from riverfahrplan.resources import default_web_dir
from riverfahrplan.web_assets import prepare_web_site
from test_native_global_publication import enabled, checked_site, snapshot, reference
from test_native_river_waterbodies import CASES
from test_native_river_build import worker, osmium, execute, prepare


def configured(tmp_path, osmium, case='base', identity='Q1', url='https://flussdiagram.me/'):
    plan, root, source = enabled(tmp_path, osmium, case, identity)
    plan['website'] = {'assets_path': str(default_web_dir()), 'site_url': url}
    return plan, root, source


def expected(plan, root, source, report, baseline, osmium):
    reference(plan, root, source, report, baseline, osmium)
    prepare_web_site(Path(plan['website']['assets_path']), baseline, plan['website']['site_url'])
    return snapshot(baseline)


@pytest.mark.parametrize('case', [c for c in CASES if c != 'nonfinite'])
@pytest.mark.parametrize('identity', ['Q1', 'R1000', 'W10'])
def test_complete_site_matches_python(case, identity, worker, osmium, tmp_path):
    plan, root, source = configured(tmp_path, osmium, case, identity)
    report = checked_site(execute(worker, plan), root, 2 if case == 'no_success' else 0)
    assert snapshot(root/'site') == expected(plan, root, source, report, tmp_path/'reference', osmium)
    assert report['publication']['website']['enabled']
    assert report['publication']['website']['object_shards'] == 256


@pytest.mark.parametrize('url', ['https://example.org/maps/', 'http://localhost:8080/', 'https://example.org/'])
def test_custom_root_url_matches_python(worker, osmium, tmp_path, url):
    plan, root, source = configured(tmp_path, osmium, url=url)
    report = checked_site(execute(worker, plan), root)
    assert snapshot(root/'site') == expected(plan, root, source, report, tmp_path/'reference', osmium)


@pytest.fixture
def built(worker, osmium, tmp_path):
    plan, root, source = configured(tmp_path, osmium)
    assets = tmp_path/'assets'; shutil.copytree(default_web_dir(), assets)
    plan['website']['assets_path'] = str(assets)
    report = checked_site(execute(worker, plan), root)
    plan['incremental'] = True
    return plan, root, source, report


def test_hit_reuses_everything(built, worker):
    plan, root, source, initial = built
    before = snapshot(root/'site')
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1 and report['batches'] == []
    assert report['publication']['cache_status'] == report['waterbodies']['cache_status'] == 'reused'
    assert snapshot(root/'site') == before


@pytest.mark.parametrize('name', ['index.html', 'app.css', 'app.js', 'fonts/B612-Regular.ttf',
                                 'rivers/Q1.html', 'rivers.html', 'sitemap.xml', 'robots.txt', 'object-index/010.json'])
def test_generated_damage_repairs_entire_site_without_models(built, worker, name):
    plan, root, source, initial = built
    before = snapshot(root/'site'); (root/'site'/name).write_bytes(b'damaged')
    report = checked_site(execute(worker, plan), root)
    assert report['publication']['cache_status'] == 'published'
    assert report['cache']['reused'] == 1 and report['batches'] == []
    assert snapshot(root/'site') == before


@pytest.mark.parametrize('name', ['fonts/B612-Regular.ttf', 'app.js', 'favicon.svg', 'app.css'])
def test_source_changes_invalidate_only_site_and_match_reference(built, worker, osmium, tmp_path, name):
    plan, root, source, initial = built
    path = Path(plan['website']['assets_path'])/name
    path.write_bytes(path.read_bytes()+b'\n')
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1 and report['batches'] == []
    assert report['waterbodies']['cache_status'] == 'reused' and report['publication']['cache_status'] == 'published'
    assert snapshot(root/'site') == expected(plan, root, source, report, tmp_path/'reference', osmium)


def test_url_and_asset_directory_rename_do_not_rebuild_models(built, worker, tmp_path):
    plan, root, source, initial = built
    renamed = tmp_path/'renamed'; Path(plan['website']['assets_path']).rename(renamed)
    plan['website']['assets_path'] = str(renamed)
    assert checked_site(execute(worker, plan), root)['publication']['cache_status'] == 'reused'
    plan['website']['site_url'] = 'https://example.org/sub/'
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1 and report['publication']['cache_status'] == 'published'
    assert 'https://example.org/sub/' in (root/'site/robots.txt').read_text()


@pytest.mark.parametrize('damage', ['missing', 'duplicate_html', 'duplicate_css', 'symlink', 'directory_symlink', 'collision'])
def test_invalid_resources_preserve_previous_snapshot(built, worker, tmp_path, damage):
    plan, root, source, initial = built
    before = snapshot(root/'site'); assets = Path(plan['website']['assets_path'])
    if damage == 'missing': (assets/'app.js').unlink()
    if damage == 'duplicate_html':
        path = assets/'index.html'; path.write_text(path.read_text()+'<script src="app.js"></script>')
    if damage == 'duplicate_css':
        path = assets/'app.css'; path.write_text(path.read_text()+"a{background:url(fonts/B612-Regular.ttf)}")
    if damage == 'symlink':
        path = assets/'app.js'; path.unlink(); path.symlink_to(assets/'metadata.js')
    if damage == 'directory_symlink':
        path = assets/'vendor'; path.rename(tmp_path/'vendor'); path.symlink_to(tmp_path/'vendor', target_is_directory=True)
    if damage == 'collision': (assets/'manifest.json').write_text('{}')
    process = execute(worker, plan)
    assert process.returncode == 1, process.stderr
    assert snapshot(root/'site') == before
    assert not json.loads((root/'build-report.json').read_text())['completed']


def test_new_core_checkpoint_does_not_change_old_site_on_global_failure(built, worker):
    plan, root, source, initial = built
    before = snapshot(root/'site')
    plan['svg_request']['stylesheet'] += '\n/* changed */'
    path = Path(plan['website']['assets_path'])/'index.html'; original = path.read_bytes()
    path.write_text('broken template')
    failed = execute(worker, plan)
    assert failed.returncode == 1
    assert snapshot(root/'site') == before
    assert (root/'rivers/Q1/river.svg').read_bytes() != before['rivers/Q1/Q1.svg']
    path.write_bytes(original)
    repaired = checked_site(execute(worker, plan), root)
    assert repaired['cache']['reused'] == 1 and repaired['batches'] == []


def test_disabling_website_removes_pages_but_keeps_data(built, worker):
    plan, root, source, initial = built
    plan['website'] = None
    result = checked_site(execute(worker, plan), root)
    assert result['cache']['reused'] == 1 and result['publication']['website'] == {'enabled': False}
    assert (root/'site/manifest.json').exists() and not (root/'site/index.html').exists()


def test_website_requires_publication(worker, osmium, tmp_path):
    plan, root, source = configured(tmp_path, osmium); plan['publication'] = False
    failed = execute(worker, plan)
    assert failed.returncode == 1 and 'website requires publication' in failed.stderr
    assert not root.exists()


@pytest.mark.parametrize('url', ['https://example.org', 'file:///tmp/', 'https://example.org/?x=y', 'https://example.org/#foo'])
def test_raw_url_rejected_before_output(worker, osmium, tmp_path, url):
    plan, root, source = configured(tmp_path, osmium, url=url)
    failed = execute(worker, plan)
    assert failed.returncode == 1 and not root.exists()


def test_helper_implies_embedded_publication(worker, osmium, tmp_path):
    plan, root, source = configured(tmp_path, osmium)
    path = tmp_path/'plan.json'
    prepare.main(['--pbf-input', str(source), '--river-id', 'Q1', '--output', str(root),
                  '--plan', str(path), '--website', '--site-url', 'https://example.org/sub', '--osmium-command', osmium])
    result = json.loads(path.read_text())
    assert result['publication'] and result['svg_request']['plan_request']['embedded']
    assert result['website']['site_url'] == 'https://example.org/sub/'


def test_website_executor_never_invokes_python(worker, osmium, tmp_path):
    import os
    plan, root, source = configured(tmp_path, osmium)
    guards = tmp_path/'guards'; guards.mkdir(); marker = tmp_path/'called'
    for name in ('python', 'python3', 'python3.12'):
        path = guards/name; path.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); path.chmod(0o755)
    checked_site(execute(worker, plan, {**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}), root)
    assert not marker.exists()


@pytest.mark.parametrize('quote', ["'", '"', ''])
def test_existing_css_and_html_versions_are_replaced(built, worker, osmium, tmp_path, quote):
    import re
    from riverfahrplan.web_assets import FONT_ASSETS
    plan, root, source, initial = built
    assets = Path(plan['website']['assets_path'])
    css = (assets/'app.css').read_text()
    for font in FONT_ASSETS:
        css = re.sub(r'url\([\'\"]?'+re.escape(font)+r'[\'\"]?\)',
                     lambda match: f'url({quote}{font}?v=old{quote})', css)
    (assets/'app.css').write_text(css)
    path = assets/'index.html'; path.write_text(path.read_text().replace('src="app.js"', 'src="app.js?v=old"'))
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1
    assert snapshot(root/'site') == expected(plan, root, source, report, tmp_path/'reference', osmium)
