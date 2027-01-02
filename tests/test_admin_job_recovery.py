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


def test_recovery_protects_results_after_external_retention_change(manager, tmp_path):
    from test_admin_retention import stored_job

    with manager.condition:
        old = stored_job(manager, manager.new_id(), age=2)
        manager._save()
        path = manager.directory / 'jobs.json'
        external = json.loads(path.read_bytes())
        external['retention_days'] = 1
        path.write_text(json.dumps(external))
        manager.persistence_error = 'pending'
    manager.close()
    snapshot, = manager.directory.glob('jobs-recovery-*.json')
    restored = JobManager(manager.project, manager.directory)
    try:
        assert restored.retention_days == 1
        assert old.name in restored.jobs and (old / 'output.log').is_file()
        assert old.name in {j['id'] for j in json.loads(path.read_bytes())['jobs']}
        assert 'pausiert' in restored.settings()['recovery_warning']
        snapshot.rename(tmp_path / snapshot.name)
        assert not restored.settings()['recovery_warning']
        restored.cleanup(force=True)
        assert not old.exists() and old.name not in restored.jobs
    finally:
        restored.close()


def test_cleanup_stays_paused_until_last_snapshot_is_moved(manager, tmp_path):
    from test_admin_retention import stored_job

    with manager.condition:
        old = stored_job(manager, manager.new_id(), age=12)
        manager._save()
        snapshots = [manager.directory / f'jobs-recovery-2026-12-2{i}T15:30:20.417880Z.json' for i in (1, 2)]
        for path in snapshots:
            path.write_bytes(b'not read')
        for path in reversed(snapshots):
            manager.next_cleanup = 0
            manager.cleanup()
            result = manager.save_settings(3)
            assert result['retention_days'] == 3
            assert str(path) in result['recovery_warning']
            assert old.is_dir() and old.name in manager.jobs
            assert path.read_bytes() == b'not read'
            path.rename(tmp_path / path.name)
        result = manager.save_settings(3)
        assert not result['recovery_warning']
        assert not old.exists() and old.name not in manager.jobs


def test_unreadable_snapshot_directory_blocks_cleanup(manager, monkeypatch):
    from test_admin_retention import stored_job

    def denied(path):
        raise PermissionError('fixture denied')

    with manager.condition:
        old = stored_job(manager, manager.new_id(), age=12)
        manager._save()
        with monkeypatch.context() as patch:
            patch.setattr(os, 'scandir', denied)
            manager.cleanup(force=True)
            assert 'fixture denied' in manager.settings()['recovery_warning']
        assert old.is_dir() and old.name in manager.jobs


def test_job_poll_refreshes_recovery_status_without_running_cleanup(http):
    server, call = http
    directory = server.jobs.directory
    snapshot = directory / 'jobs-recovery-2026-12-22T15:30:20.417880Z.json'

    def poll():
        status, _, body = call('/api/jobs?state=1')
        assert status == 200
        return json.loads(body)

    before = poll()
    assert not before['recovery_warning']
    snapshot.write_bytes(b'not read')
    assert str(snapshot) in poll()['recovery_warning']
    assert snapshot.read_bytes() == b'not read'
    snapshot.unlink()
    assert poll() == before
    assert json.loads(call('/api/jobs')[2]) == before['jobs']
