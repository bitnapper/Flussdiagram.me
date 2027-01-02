"""Protect external edits to the live job history, including during cancellation."""
import json
import os
import sys

import pytest

from test_admin_console import http, manager, project, wait_for
from test_admin_retention import stored_job


@pytest.mark.parametrize('change', ['edited', 'damaged', 'removed', 'symlink'])
def test_external_change_blocks_new_jobs_settings_and_cleanup(manager, change):
    path = manager.directory / 'jobs.json'
    with manager.condition:
        expired = stored_job(manager, manager.new_id())
        manager._save()
        original = path.read_bytes()
        if change == 'edited':
            info = path.stat()
            path.write_bytes(original.replace(b'"retention_days": 6', b'"retention_days": 9'))
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        elif change == 'damaged':
            path.write_bytes(b'{')
        else:
            path.unlink()
            if change == 'symlink':
                other = manager.directory / 'external'
                other.write_bytes(original)
                path.symlink_to(other)
        external = path.read_bytes() if path.exists() else None
        before = set(manager.directory.iterdir())
        with pytest.raises(OSError, match='jobs.json'):
            manager.save_settings(2)
        assert manager.retention_days == 6
        with pytest.raises(OSError, match='jobs.json'):
            manager.submit('gkz')
        manager.cleanup(force=True)
        assert expired.is_dir() and list(manager.jobs) == [expired.name]
        assert set(manager.directory.iterdir()) == before
        assert path.is_symlink() == (change == 'symlink')
        assert (path.read_bytes() if path.exists() else None) == external
        assert 'jobs.json' in manager.listing(include_state=True)['history_warning']
        path.unlink(missing_ok=True)
        path.write_bytes(original)
        assert not manager.listing(include_state=True)['history_warning']
        manager.save_settings(2)
        assert not expired.exists()


def test_conflict_pauses_queue_and_allows_cancellation(manager, http, monkeypatch):
    _, call = http
    path = manager.directory / 'jobs.json'
    ran = []

    def command(job):
        ran.append(job['id'])
        return [sys.executable, '-c', 'import time; time.sleep(30)' if len(ran) == 1 else 'pass']

    monkeypatch.setattr(manager, 'command', command)
    active = manager.submit('gkz')['id']
    queued = manager.submit('gkz')['id']
    wait_for(lambda: manager.process is not None)
    original = path.read_bytes()
    path.write_bytes(b'external')
    assert 'jobs.json' in json.loads(call('/api/jobs?state=1')[2])['history_warning']
    manager.cancel(active)
    wait_for(lambda: manager.jobs[active]['status'] == 'cancelled')
    assert manager.jobs[queued]['status'] == 'queued'
    assert manager.thread.is_alive() and ran == [active]
    assert path.read_bytes() == b'external'
    with manager.condition:
        path.write_bytes(original)
        manager.condition.notify_all()
    wait_for(lambda: manager.jobs[queued]['status'] == 'completed')
    with manager.condition:
        assert [j['status'] for j in json.loads(path.read_text())['jobs']] == ['cancelled', 'completed']
    assert ran == [active, queued]


def test_conflict_before_start_never_runs_queued_job(manager, monkeypatch):
    path = manager.directory / 'jobs.json'
    ran = []
    monkeypatch.setattr(manager, 'command', lambda job: ran.append(job['id']) or [sys.executable, '-c', 'pass'])
    with manager.condition:
        queued = manager.submit('gkz')['id']
        path.write_bytes(b'changed')
    with pytest.raises(OSError, match='jobs.json'):
        manager.save_settings(1)
    manager.cancel(queued)
    manager.close()
    assert not ran and path.read_bytes() == b'changed'


def test_concurrent_first_history_creation_preserves_external_file(project, tmp_path, monkeypatch):
    from flussdiagramme.admin_jobs import JobManager

    directory = tmp_path / 'jobs'
    path = directory / 'jobs.json'
    link = os.link

    def create_first(source, target):
        path.write_bytes(b'external')
        link(source, target)

    monkeypatch.setattr(os, 'link', create_first)
    with pytest.raises(FileExistsError):
        JobManager(project, directory)
    assert path.read_bytes() == b'external'
    assert {p.name for p in directory.iterdir()} == {'.console.lock', 'jobs.json'}


def test_external_edit_after_submit_preflight_rolls_back_job(manager, monkeypatch):
    path = manager.directory / 'jobs.json'
    before = set(manager.directory.iterdir())
    save = manager._save

    def edit_then_save():
        path.write_bytes(b'external')
        save()

    monkeypatch.setattr(manager, '_save', edit_then_save)
    with pytest.raises(OSError, match='jobs.json'):
        manager.submit('gkz')
    assert path.read_bytes() == b'external'
    assert not manager.jobs and set(manager.directory.iterdir()) == before


@pytest.mark.parametrize('cancel', [False, True])
def test_conflict_while_saving_start_preserves_queue_order(manager, monkeypatch, cancel):
    path = manager.directory / 'jobs.json'
    save = manager._save
    ran = []
    original = None

    def conflict_at_start():
        nonlocal original
        if original is None and any(job['status'] == 'running' for job in manager.jobs.values()):
            original = path.read_bytes()
            path.write_bytes(b'external')
        save()

    def command(job):
        ran.append(job['id'])
        return [sys.executable, '-c', 'pass']

    monkeypatch.setattr(manager, '_save', conflict_at_start)
    monkeypatch.setattr(manager, 'command', command)
    with manager.condition:
        first = manager.submit('gkz')['id']
        second = manager.submit('gkz')['id']
    wait_for(lambda: original is not None)
    with manager.condition:
        assert path.read_bytes() == b'external'
        assert list(manager.jobs.values()) == json.loads(original)['jobs']
        assert not ran and manager.current is None and manager.persistence_error is None
        if cancel:
            manager.cancel(first)
            assert path.read_bytes() == b'external'
        path.write_bytes(original)
        manager.condition.notify_all()

    wait_for(lambda: manager.jobs[second]['status'] == 'completed')
    with manager.condition:
        saved = json.loads(path.read_text())['jobs']
        assert saved == list(manager.jobs.values())
        assert saved[0]['status'] == ('cancelled' if cancel else 'completed')
        assert ('started' in saved[0]) == (not cancel)
        assert ran == ([second] if cancel else [first, second])
