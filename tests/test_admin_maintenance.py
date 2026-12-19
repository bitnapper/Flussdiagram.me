"""Local maintenance must preserve active jobs and unrelated files."""
from http.client import HTTPConnection
import json
import threading

import pytest

from flussdiagramme.admin_config import pbf_inventory
from flussdiagramme.admin_console import AdminServer
from flussdiagramme.admin_jobs import JobManager, pbf_update_lock
from test_admin_console import project


@pytest.fixture
def manager(project, tmp_path):
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    manager = JobManager(project, project_root=checkout)
    yield manager
    manager.close()


def local_file(manager):
    directory = manager.project_root / 'var/pbf'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'dach-latest.osm.pbf'
    path.write_bytes(b'local PBF fixture')
    return path, pbf_inventory(directory)[0]['revision']


def test_delete_removes_only_selected_file(manager):
    path, revision = local_file(manager)
    other = path.with_name('france-latest.osm.pbf')
    other.write_bytes(b'keep')
    result = manager.delete_pbf(path.name, revision)
    assert not path.exists() and other.read_bytes() == b'keep'
    assert [row['name'] for row in result['pbf_files']] == [other.name]


def test_delete_rejects_changed_file_and_symlink(manager):
    path, revision = local_file(manager)
    path.write_bytes(b'newer PBF fixture content')
    with pytest.raises(ValueError, match='geändert'):
        manager.delete_pbf(path.name, revision)
    assert path.read_bytes() == b'newer PBF fixture content'
    link = path.with_name('linked.osm.pbf')
    link.symlink_to(path)
    with pytest.raises(ValueError):
        manager.delete_pbf(link.name, revision)
    assert link.is_symlink() and path.exists()


@pytest.mark.parametrize('name', ['../dach-latest.osm.pbf', '/tmp/other.osm.pbf', 'jobs.json', ''])
def test_delete_rejects_arbitrary_paths(manager, name):
    with pytest.raises(ValueError):
        manager.delete_pbf(name, 'revision')


@pytest.mark.parametrize('status', ['queued', 'running'])
def test_maintenance_refuses_active_jobs(manager, status):
    path, revision = local_file(manager)
    with manager.condition:
        manager.jobs['fixture'] = dict(status=status)
        try:
            with pytest.raises(ValueError, match='Abschluss'):
                manager.delete_pbf(path.name, revision)
            with pytest.raises(ValueError, match='Zuerst'):
                manager.prepare_shutdown()
            assert not manager.stopping and path.exists()
        finally:
            manager.jobs.pop('fixture')


def test_delete_uses_shared_pbf_lock(manager):
    path, revision = local_file(manager)
    with pbf_update_lock(manager.project_root):
        with pytest.raises(ValueError, match='anderen Konsole'):
            manager.delete_pbf(path.name, revision)
    assert path.exists()


def test_shutdown_stops_accepting_jobs(manager):
    manager.prepare_shutdown()
    assert manager.stopping
    with pytest.raises(ValueError, match='beendet'):
        manager.submit('gkz')
    assert not manager.jobs


def test_http_delete_and_shutdown_require_csrf_and_shutdown_releases_server(manager):
    path, revision = local_file(manager)
    server = AdminServer(manager.project, manager, 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    def post(url, body, token=False):
        client = HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        headers = {'Content-Type': 'application/json'}
        if token: headers['X-CSRF-Token'] = server.token
        client.request('POST', url, json.dumps(body), headers)
        response = client.getresponse()
        result = response.status, json.loads(response.read())
        client.close()
        return result
    try:
        body = dict(name=path.name, revision=revision)
        assert post('/api/pbf/delete', body)[0] == 403
        assert path.exists()
        assert post('/api/pbf/delete', body, True)[0] == 200
        assert not path.exists()
        assert post('/api/shutdown', {})[0] == 403
        assert not manager.stopping
        assert post('/api/shutdown', {}, True)[0] == 200
        worker.join(timeout=3)
        assert not worker.is_alive() and manager.stopping
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
