"""Simulate a full filesystem without filling the disk or running real jobs."""
import errno
import json
import os
import sys
import threading

import pytest

from test_admin_console import http, manager, project, wait_for


def full(*args, **kwargs):
    raise OSError(errno.ENOSPC, 'No space left on device')


def saved(manager):
    return json.loads((manager.directory / 'jobs.json').read_text())['jobs']


def test_rejected_submission_cannot_run_later(manager, monkeypatch):
    ran = []
    def command(job):
        ran.append(job['id'])
        return [sys.executable, '-c', 'pass']

    monkeypatch.setattr(manager, 'command', command)
    before = set(manager.directory.iterdir())
    with manager.condition:
        with monkeypatch.context() as patch:
            patch.setattr(os, 'replace', full)
            with pytest.raises(OSError, match='No space'):
                manager.submit('gkz')
        assert not manager.jobs and not saved(manager)
        assert set(manager.directory.iterdir()) == before
        accepted = manager.submit('gkz')['id']
    wait_for(lambda: manager.jobs[accepted].get('finished'))
    assert ran == [accepted]


def test_config_snapshot_failure_removes_new_directory(manager, monkeypatch):
    before = set(manager.directory.iterdir())
    monkeypatch.setattr(manager, 'validate', lambda *args: None)
    monkeypatch.setattr(manager, 'pbf_configuration', lambda: (b'PBF_REGIONS=dach', ['dach']))
    monkeypatch.setattr(os, 'fchmod', full)
    with pytest.raises(OSError, match='No space'):
        manager.submit('pbf_update')
    assert set(manager.directory.iterdir()) == before
    assert not manager.jobs and not saved(manager)


def test_start_requires_saved_status(manager, monkeypatch):
    save = manager._save
    ran = []

    def fail_start():
        if any(job['status'] == 'running' for job in manager.jobs.values()):
            full()
        save()

    def command(job):
        ran.append(job['id'])
        return [sys.executable, '-c', 'pass']

    monkeypatch.setattr(manager, 'command', command)
    with monkeypatch.context() as patch:
        patch.setattr(manager, '_save', fail_start)
        rejected = manager.submit('gkz')['id']
        wait_for(lambda: saved(manager)[0]['status'] == 'failed')
    assert 'nicht gestartet' in manager.jobs[rejected]['error']
    accepted = manager.submit('gkz')['id']
    wait_for(lambda: saved(manager)[1]['status'] == 'completed')
    assert ran == [accepted]


def test_retry_completion_before_next_job(manager, http, monkeypatch):
    _, call = http
    save = manager._save
    writable = threading.Event()
    ran = []

    def fail_completion():
        if not writable.is_set() and any(job['status'] == 'completed' for job in manager.jobs.values()):
            full()
        save()

    def command(job):
        ran.append(job['id'])
        return [sys.executable, '-c', 'pass']

    monkeypatch.setattr(manager, 'command', command)
    monkeypatch.setattr(manager, '_save', fail_completion)
    with manager.condition:
        first = manager.submit('gkz')['id']
        second = manager.submit('gkz')['id']
    wait_for(lambda: manager.persistence_error)
    assert manager.thread.is_alive() and ran == [first]
    assert [job['status'] for job in saved(manager)] == ['running', 'queued']
    snapshot = json.loads(call('/api/jobs?state=1')[2])
    assert 'No space' in snapshot['persistence_error']
    assert snapshot['jobs'] == json.loads(call('/api/jobs')[2])
    assert {job['id']: job['status'] for job in snapshot['jobs']} == {first: 'completed', second: 'queued'}
    with manager.condition:
        writable.set()
        manager.condition.notify_all()
    wait_for(lambda: all(job['status'] == 'completed' for job in saved(manager)))
    assert not manager.persistence_error
    assert ran == [first, second]


def test_cancel_still_stops_process_and_skips_waiting_job(manager, monkeypatch):
    monkeypatch.setattr(manager, 'command', lambda job: [sys.executable, '-c', 'import time; time.sleep(30)'])
    active = manager.submit('gkz')['id']
    queued = manager.submit('gkz')['id']
    wait_for(lambda: manager.process is not None)
    with monkeypatch.context() as patch:
        patch.setattr(manager, '_save', full)
        manager.cancel(queued)
        manager.cancel(active)
        wait_for(lambda: manager.jobs[active]['status'] == 'cancelled')
        assert manager.jobs[queued]['status'] == 'cancelled'
        with pytest.raises(OSError, match='No space'):
            manager.prepare_shutdown()
        assert not manager.stopping
    manager.close()
    assert [job['status'] for job in saved(manager)] == ['cancelled', 'cancelled']


def test_cleanup_retries_after_removing_expired_directory(manager, monkeypatch):
    from test_admin_retention import stored_job

    with manager.condition:
        directory = stored_job(manager, manager.new_id())
        manager._save()
        with monkeypatch.context() as patch:
            patch.setattr(manager, '_save', full)
            manager.cleanup(force=True)
        assert not directory.exists() and not manager.jobs
        assert manager.persistence_error and saved(manager)
    wait_for(lambda: not saved(manager))
    assert manager.thread.is_alive()
