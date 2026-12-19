"""Timestamp folders, persisted retention, and deletion boundaries."""
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import sys
import threading

import pytest

from flussdiagramme import admin_jobs
from flussdiagramme.admin_console import AdminServer
from flussdiagramme.admin_jobs import JobManager
from test_admin_console import project, manager, wait_for, write


def stored_job(manager, ident, *, age=7, status='completed', source=None, created_age=None):
    stamp = datetime.now(timezone.utc)
    job = dict(id=ident, action='gkz', status=status, identity=None,
               created=(stamp-timedelta(days=created_age or age)).isoformat(),
               finished=(stamp-timedelta(days=age)).isoformat(), options={})
    if source: job['options']['source_job'] = source
    manager.jobs[ident] = job
    directory = manager.directory / ident
    directory.mkdir()
    (directory / 'output.log').write_text('fixture')
    return directory


def test_new_job_has_iso8601_folder_and_download(manager, monkeypatch):
    monkeypatch.setattr(manager, 'command', lambda job:[sys.executable,'-c','pass'])
    job = manager.submit('gkz')
    assert JobManager.valid_id(job['id'])
    assert job['id'].endswith('Z') and 'T' in job['id']
    assert datetime.fromisoformat(job['id'].replace('Z','+00:00'))
    directory = manager.directory / job['id']
    assert directory.is_dir()
    wait_for(lambda: manager.jobs[job['id']]['status'] == 'completed')
    assert manager.file(job['id'],'output.log').is_file()


def test_timestamp_collisions_use_next_microsecond(manager, monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls,tz=None): return cls(2026,11,22,19,45,12,123456,tzinfo=timezone.utc)
    monkeypatch.setattr(admin_jobs,'datetime',Frozen)
    first = manager.new_id()
    (manager.directory / first).mkdir()
    second = manager.new_id()
    assert first == '2026-11-22T19:45:12.123456Z'
    assert second == '2026-11-22T19:45:12.123457Z'
    assert JobManager.valid_id(second)


@pytest.mark.parametrize('ident',['2026-02-31T19:45:12.123456Z','../2026-11-22',
                                  '/tmp/other','a'*31,'2026-11-22T19:45:12Z',''])
def test_invalid_directory_ids_are_rejected(ident):
    assert not JobManager.valid_id(ident)


@pytest.mark.parametrize('status',['completed','failed','cancelled','interrupted'])
def test_expire_old_jobs_including_legacy_folders(manager,status):
    with manager.condition:
        old = stored_job(manager,'a'*32,status=status)
        current = stored_job(manager,'2026-11-22T19:45:12.123456Z',age=1,created_age=20)
        manager._save()
        manager.cleanup(force=True)
        assert not old.exists() and current.exists()
        assert list(manager.jobs) == [current.name]
        state = json.loads((manager.directory / 'jobs.json').read_text())
        assert [j['id'] for j in state['jobs']] == [current.name]
        assert state['retention_days'] == 6


def test_active_jobs_and_transitive_source_dependencies_are_protected(manager):
    with manager.condition:
        source = stored_job(manager,'a'*32)
        middle = stored_job(manager,'b'*32,source=source.name)
        running = stored_job(manager,'c'*32,status='running',source=middle.name)
        queued = stored_job(manager,'d'*32,status='queued')
        manager.current = running.name
        manager.cleanup(force=True)
        assert all(p.exists() for p in [source,middle,running,queued])
        manager.jobs[running.name]['status'] = 'completed'
        manager.jobs[queued.name]['status'] = 'cancelled'
        manager.current = None
        manager.cleanup(force=True)
        assert not any(p.exists() for p in [source,middle,running,queued])


def test_expiration_removes_report_registration_and_manually_deleted_jobs(manager,tmp_path):
    with manager.condition:
        old = stored_job(manager,'a'*32)
        report = old / 'review.csv'; report.write_text('qid,name,status\nQ1,Test,warning\n')
        manager.project.add_report(report)
        external = tmp_path / 'external.csv'; external.write_text('qid,name,status\n')
        manager.project.add_report(external)
        missing = stored_job(manager,'b'*32,age=1)
        shutil.rmtree(missing)
        manager.cleanup(force=True)
        assert not manager.jobs
        assert manager.project.report_paths == [external]
        manager.project.reload()
        assert not any('review.csv' in warning for warning in manager.project.warnings)


def test_cleanup_ignores_unknown_folders_and_never_follows_symlinks(manager,tmp_path):
    with manager.condition:
        old = stored_job(manager,'a'*32)
        outside = tmp_path / 'outside'; outside.mkdir(); secret = outside / 'keep'; secret.write_text('keep')
        (old / 'link').symlink_to(outside,target_is_directory=True)
        linked = stored_job(manager,'b'*32); shutil.rmtree(linked); linked.symlink_to(outside,target_is_directory=True)
        unknown = manager.directory / 'unrelated'; unknown.mkdir()
        manager.cleanup(force=True)
        assert secret.read_text() == 'keep' and linked.is_symlink() and unknown.is_dir()
        assert not old.exists() and linked.name in manager.jobs
        assert 'Symlink' in manager.settings()['cleanup_error']


def test_retention_setting_persists_and_is_used_on_startup(project):
    manager = JobManager(project)
    directory = manager.directory
    try:
        assert manager.settings()['retention_days'] == 6
        manager.save_settings(12)
        with manager.condition:
            old = stored_job(manager,'a'*32,age=13)
            recent = stored_job(manager,'2026-11-22T19:45:12.123456Z',age=7)
            manager._save()
    finally:
        manager.close()
    manager = JobManager(project,directory)
    try:
        assert manager.settings()['retention_days'] == 12
        assert not old.exists() and recent.exists()
        manager.save_settings(6)
        assert not recent.exists() and not manager.listing()
    finally:
        manager.close()


@pytest.mark.parametrize('days',[0,-1,3651,True,'6',1.5,None])
def test_invalid_retention_does_not_change_settings_or_delete_files(manager,days):
    with manager.condition:
        old = stored_job(manager,'a'*32)
        with pytest.raises(ValueError,match='Aufbewahrungszeit'): manager.save_settings(days)
        assert manager.retention_days == 6 and old.is_dir()


def test_cleanup_failure_keeps_job_and_reports_error(manager,monkeypatch):
    with manager.condition:
        old = stored_job(manager,'a'*32)
        def denied(path): raise PermissionError('fixture denied')
        monkeypatch.setattr(shutil,'rmtree',denied)
        result = manager.save_settings(6)
        assert old.is_dir() and old.name in manager.jobs
        assert 'fixture denied' in result['cleanup_error']


def test_legacy_state_gets_six_day_default_and_keeps_interrupted_job(project):
    directory = project.root.parent / (project.root.name+'-admin')
    old_id, active_id = 'a'*32, 'b'*32
    stamp = (datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
    jobs = [dict(id=ident,action='gkz',status=status,created=stamp,finished=stamp,options={})
            for ident,status in [(old_id,'completed'),(active_id,'running')]]
    for ident in [old_id,active_id]: (directory / ident).mkdir(parents=True)
    write(directory / 'jobs.json',dict(schema_version=1,build=str(project.root),jobs=jobs))
    manager = JobManager(project,directory)
    try:
        assert manager.retention_days == 6
        assert not (directory / old_id).exists()
        assert manager.jobs[active_id]['status'] == 'interrupted'
        assert (directory / active_id).is_dir()
    finally:
        manager.close()


@pytest.mark.parametrize('finished',['invalid','2026-11-22T10:00:00',42])
def test_unknown_completion_time_does_not_delete_results(manager,finished):
    with manager.condition:
        old = stored_job(manager,'a'*32)
        manager.jobs[old.name]['finished'] = finished
        manager.cleanup(force=True)
        assert old.is_dir() and old.name in manager.jobs


def test_settings_http_requires_csrf_and_validates_input(manager):
    server = AdminServer(manager.project,manager,0)
    worker = threading.Thread(target=server.serve_forever,daemon=True); worker.start()
    def request(method,body=None,token=False):
        client = HTTPConnection('127.0.0.1',server.server_port,timeout=3)
        headers = {'Content-Type':'application/json'}
        if token: headers['X-CSRF-Token'] = server.token
        client.request(method,'/api/settings',None if body is None else json.dumps(body),headers)
        response = client.getresponse(); result = response.status,json.loads(response.read()); client.close()
        return result
    try:
        assert request('GET')[1]['retention_days'] == 6
        assert request('POST',{'retention_days':12})[0] == 403
        assert request('POST',{'retention_days':12},True)[1]['retention_days'] == 12
        assert request('GET')[1]['retention_days'] == 12
        assert request('POST',{'retention_days':0},True)[0] == 400
        assert request('POST',{'retention_days':3,'extra':True},True)[0] == 404
    finally:
        server.shutdown(); server.server_close(); worker.join(timeout=3)
