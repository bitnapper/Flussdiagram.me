import fcntl
from hashlib import sha256
import os
from pathlib import Path
import subprocess

import pytest

from riverfahrplan import website_refresh as refresh
from riverfahrplan.web_assets import (BUILD_TIME_MARKERS, FONT_ASSETS, VERSIONED_ASSETS,
                                    copy_web_assets, read_legal_metadata)


@pytest.fixture
def build(tmp_path):
    root = tmp_path / 'dist-test'
    site = root / 'site'
    site.mkdir(parents=True)
    (root / '.native-build.json').write_text('{}')
    (site / 'manifest.json').write_text('{"rivers":[]}')
    build_start, build_end = BUILD_TIME_MARKERS
    (site / 'impressum.html').write_text(
        refresh.START + 'saved date' + refresh.END + build_start + 'saved build' + build_end
    )
    (site / 'rivers').mkdir()
    (site / 'rivers/keep.svg').write_text('unchanged diagram')
    source = tmp_path / 'assets'
    source.mkdir()
    for name in set(FONT_ASSETS + VERSIONED_ASSETS):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('asset')
    (source / 'app.css').write_text('\n'.join(f'a{{src:url({name})}}' for name in FONT_ASSETS))
    (source / 'index.html').write_text(''.join(f'<script src="{name}"></script>' for name in VERSIONED_ASSETS))
    (source / 'impressum.html').write_text(
        'contact' + refresh.START + 'missing' + refresh.END + build_start + 'unknown build' + build_end
    )
    (source / 'datenschutz.html').write_text('privacy')
    return root, site, source


def test_copy_assets_preserves_published_dates(build):
    _, site, source = build
    copy_web_assets(source, site, legal_metadata=read_legal_metadata(site / 'impressum.html'))
    legal = (site / 'impressum.html').read_text()
    assert 'contact' in legal and 'saved date' in legal and 'saved build' in legal


def test_refresh_without_any_model_or_pbf_keeps_data_date(build, monkeypatch):
    root, site, source = build
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('must not run osmium'))
    manifest = (site / 'manifest.json').read_bytes()
    assert refresh.refresh(root, source=source) == 0
    assert 'saved date' in (site / 'impressum.html').read_text()
    assert 'missing' not in (site / 'impressum.html').read_text()
    assert 'saved build' in (site / 'impressum.html').read_text()
    assert (site / 'rivers/keep.svg').read_text() == 'unchanged diagram'
    assert (site / 'manifest.json').read_bytes() == manifest
    assert (site / 'sitemap.xml').is_file()


@pytest.mark.parametrize('override', [[], ['--rust-command', 'explicit-worker']])
def test_cli_selects_both_rust_generators(build, monkeypatch, override):
    root, site, source = build
    monkeypatch.setenv('BUILD_RUST_COMMAND', 'configured-worker')
    calls = []
    original = refresh.build_seo_files

    def generate(stage, versions, site_url, **options):
        assert stage != site
        calls.append(options)
        return original(stage, versions, site_url)

    monkeypatch.setattr(refresh, 'build_seo_files', generate)
    assert refresh.main(['--output', str(root), '--web-assets', str(source), *override]) == 0
    assert calls == [{
        'html_backend': 'rust', 'sitemap_backend': 'rust',
        'rust_command': 'explicit-worker' if override else 'configured-worker',
    }]


def test_refresh_with_rust_publishes_pages_and_custom_sitemap_url(build, monkeypatch):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker:
        pytest.skip('optional Rust worker required')
    from riverfahrplan import web_assets

    def forbidden(*args, **kwargs):
        pytest.fail('Python SEO generator was called')

    monkeypatch.setattr(web_assets, '_write_seo_html_python', forbidden)
    monkeypatch.setattr(web_assets, '_write_sitemaps_python', forbidden)
    root, site, source = build
    (site / 'manifest.json').write_text('{"rivers":[{"wikidata_id":"Q1","name":"Testfluss"}]}')
    url = 'https://example.test/subdir/'
    assert refresh.refresh(root, source=source, site_url=url, rust_command=worker) == 1
    assert 'saved date' in (site / 'impressum.html').read_text()
    assert 'Testfluss' in (site / 'rivers/Q1.html').read_text()
    assert url + 'rivers/Q1.html' in (site / 'sitemap.xml').read_text()
    assert f'Sitemap: {url}sitemap.xml\n' in (site / 'robots.txt').read_text()
    assert (site / 'rivers/keep.svg').read_text() == 'unchanged diagram'


def test_header_date_is_published_and_only_header_is_read(build, tmp_path, monkeypatch):
    root, site, source = build
    pbf = tmp_path / 'dach<&.pbf'
    pbf.write_bytes(b'fixture')
    def run(command, **kwargs):
        assert command == ['osmium', 'fileinfo', '-g', 'header.option.osmosis_replication_timestamp', str(pbf)]
        return subprocess.CompletedProcess(command, 0, '2026-10-26T21:24:46Z\n', '')
    monkeypatch.setattr(subprocess, 'run', run)
    refresh.refresh(root, [pbf], source=source)
    html = (site / 'impressum.html').read_text()
    assert '<time datetime="2026-10-26T21:24:46Z">' in html
    assert 'dach&lt;&amp;.pbf' in html
    assert 'saved build' in html


@pytest.mark.parametrize('stamp', ['2025-02-29T00:00:00Z', '<script>', '2026-10-26T25:00:00Z'])
def test_bad_header_preserves_existing_site(build, tmp_path, monkeypatch, stamp):
    root, site, source = build
    pbf = tmp_path / 'input.pbf'; pbf.touch()
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, stamp, ''))
    before = (site / 'impressum.html').read_bytes()
    with pytest.raises(ValueError):
        refresh.refresh(root, [pbf], source=source)
    assert (site / 'impressum.html').read_bytes() == before


def test_supervisor_lock_prevents_concurrent_refresh(build):
    root, site, source = build
    key = sha256(str(root.resolve()).encode()).hexdigest()
    with (root.parent / f'.native-run-{key}.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            refresh.refresh(root, source=source)


def test_generated_output_symlink_rejected_before_install(build, tmp_path):
    root, site, source = build
    outside = tmp_path / 'outside'; outside.write_text('safe')
    (site / 'app.js').symlink_to(outside)
    before = (site / 'impressum.html').read_bytes()
    with pytest.raises(ValueError):
        refresh.refresh(root, source=source)
    assert outside.read_text() == 'safe'
    assert (site / 'impressum.html').read_bytes() == before


def test_custom_assets_cannot_overwrite_river_data(build):
    root, site, source = build
    (source / 'rivers').mkdir()
    (source / 'rivers/keep.svg').write_text('replacement')
    with pytest.raises(ValueError, match='kollidiert'):
        refresh.refresh(root, source=source)
    assert (site / 'rivers/keep.svg').read_text() == 'unchanged diagram'
