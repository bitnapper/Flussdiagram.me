"""Automatic GKZ reuse requires fresh native verification and intact output."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from flussdiagramme import catchment_cache as cache
from flussdiagramme.native_build_output import with_catchments


@pytest.fixture
def build(tmp_path, monkeypatch):
    site = tmp_path / 'site'
    (site / 'catchments').mkdir(parents=True)
    for name in ('audit.csv', 'official.csv', 'report.json', 'state.json', 'index.json'):
        (site / ('catchments-' + name)).write_bytes(b'{}')
    (site / 'catchments/Q1-polygon.geojson').write_bytes(b'{}')
    archive = tmp_path / 'source.zip'
    archive.write_bytes(b'archive')
    ogr = tmp_path / 'ogr2ogr'
    ogr.write_bytes(b'ogr')
    monkeypatch.setattr(cache.shutil, 'which', lambda name: str(ogr))
    return tmp_path, archive


def native(root, digest='a'):
    path = root / 'new'
    path.write_text(json.dumps({'schema': 4, 'outputs': digest * 64}))
    path.replace(root / cache.NATIVE)


@pytest.mark.parametrize('name', [
    'source.zip', 'ogr2ogr', 'site/catchments/Q1-polygon.geojson', 'site/catchments-index.json',
    'site/catchments-audit.csv', 'site/catchments-official.csv', 'site/catchments-report.json',
    'site/catchments-state.json', cache.RECEIPT,
])
def test_same_size_edits_invalidate_receipt(build, name):
    root, archive = build
    native(root)
    key = cache.inputs(root, archive, None)
    cache.save(root, archive, None, key)
    assert cache.reusable(root, key)
    path = root / name
    info = path.stat()
    path.write_bytes(b'x' * info.st_size)
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert not cache.reusable(root, cache.inputs(root, archive, None))


def test_stale_native_receipt_and_missing_outputs(build):
    root, archive = build
    native(root)
    key = cache.inputs(root, archive, None)
    cache.save(root, archive, None, key)
    old = cache.native_stamp(root)
    assert cache.inputs(root, archive, old) is None
    native(root, 'b')
    assert not cache.reusable(root, cache.inputs(root, archive, old))
    (root / 'site/catchments/Q1-polygon.geojson').unlink()
    assert not cache.reusable(root, key)
    (root / cache.NATIVE).write_text('broken')
    assert cache.inputs(root, archive, old) is None


def test_wrapper_skips_only_verified_incremental_import(build, monkeypatch, capsys):
    root, archive = build
    calls = []

    def run(command, **kwargs):
        if command[0] == 'native':
            native(root)
            Path(kwargs['env']['FLUSSDIAGRAMME_BUILD_SUMMARY']).write_text('done')
        else:
            calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, 'run', run)
    args = [str(root), str(archive), '4', '--', 'native']
    assert with_catchments(args) == 0
    assert with_catchments([*args, '--incremental']) == 0
    assert len(calls) == 1
    assert 'wiederverwendet' in capsys.readouterr().out
    assert with_catchments(args) == 0
    assert len(calls) == 2


def test_failed_import_does_not_create_receipt(build, monkeypatch):
    root, archive = build

    def run(command, **kwargs):
        if command[0] == 'native':
            native(root)
            Path(kwargs['env']['FLUSSDIAGRAMME_BUILD_SUMMARY']).write_text('done')
            return subprocess.CompletedProcess(command, 0)
        return subprocess.CompletedProcess(command, 9)

    monkeypatch.setattr(subprocess, 'run', run)
    assert with_catchments([str(root), str(archive), '4', '--', 'native', '--incremental']) == 9
    assert not (root / cache.RECEIPT).exists()
