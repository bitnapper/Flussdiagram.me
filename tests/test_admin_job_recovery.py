"""Last-resort job snapshots are diagnostic only and never replayed."""
import errno
import json
import os
from pathlib import Path

import pytest

from flussdiagramme.admin_jobs import JobManager
from test_admin_console import http, manager, project


def conflict(manager):
    path = manager.directory / 'jobs.json'
    with manager.condition:
        ident = manager.submit('gkz')['id']
        external = json.loads(path.read_bytes())
        external['retention_days'] = 42
        raw = json.dumps(external).encode()
        path.write_bytes(raw)
        manager.cancel(ident)
    return path, ident, raw


def test_recovery_after_conflict_preserves_both_versions(manager, capsys):
    path, ident, raw = conflict(manager)
    manager.close()
    manager.close()
    assert path.read_bytes() == raw
    snapshot, = manager.directory.glob('jobs-recovery-*.json')
    assert snapshot.stat().st_mode & 0o777 == 0o600
    assert str(snapshot) in capsys.readouterr().err
    saved = json.loads(snapshot.read_bytes())
    assert saved['build'] == str(manager.project.root)
    assert saved['retention_days'] == 6 and saved['schema_version'] == 1
    assert saved['jobs'] == [manager.jobs[ident]]
    assert saved['jobs'][0]['status'] == 'cancelled'
    restored = JobManager(manager.project, manager.directory)
    try:
        assert str(snapshot) in capsys.readouterr().err
        assert restored.retention_days == 42
        assert restored.jobs[ident]['status'] == 'interrupted'
    finally:
        restored.close()
    assert json.loads(snapshot.read_bytes()) == saved


def test_final_retry_success_needs_no_snapshot(manager):
    path = manager.directory / 'jobs.json'
    with manager.condition:
        ident = manager.submit('gkz')['id']
        original = path.read_bytes()
        path.write_bytes(b'changed')
        manager.cancel(ident)
        path.write_bytes(original)
    manager.close()
    assert json.loads(path.read_bytes())['jobs'][0]['status'] == 'cancelled'
    assert not list(manager.directory.glob('jobs-recovery-*'))


def test_recovery_write_failure_releases_lock(manager, monkeypatch, capsys):
    path, _, raw = conflict(manager)
    before = set(manager.directory.iterdir())

    def full(fd):
        raise OSError(errno.ENOSPC, 'No space left on device')

    monkeypatch.setattr(os, 'fsync', full)
    manager.close()
    assert 'No space left' in capsys.readouterr().err
    assert manager.file_lock.closed and path.read_bytes() == raw
    assert set(manager.directory.iterdir()) == before


def test_recovery_never_overwrites_existing_file(manager, monkeypatch):
    path, _, raw = conflict(manager)
    link = os.link

    def concurrent(source, target):
        if not list(manager.directory.glob('jobs-recovery-*')):
            Path(target).write_bytes(b'older')
        link(source, target)

    monkeypatch.setattr(os, 'link', concurrent)
    manager.close()
    assert path.read_bytes() == raw
    old, new = sorted(manager.directory.glob('jobs-recovery-*'))
    assert old.read_bytes() == b'older'
    assert json.loads(new.read_bytes())['jobs'][0]['status'] == 'cancelled'


@pytest.fixture
def existing_snapshot(project):
    directory = project.root.parent / 'var/tmp/admin' / project.root.name
    directory.mkdir(parents=True)
    path = directory / 'jobs-recovery-2026-12-22T15:30:20.417880Z.json'
    path.write_bytes(b'not even JSON')
    (directory / 'jobs-recovery-2026-12-23T15:30:20.417880Z.json').symlink_to(path)
    return path


def test_recovery_notice_does_not_load_snapshot(existing_snapshot, http):
    _, call = http
    status, _, body = call('/api/summary')
    assert status == 200
    assert any(str(existing_snapshot) in w for w in json.loads(body)['warnings'])
    assert json.loads(call('/api/jobs')[2]) == []
    assert existing_snapshot.read_bytes() == b'not even JSON'
