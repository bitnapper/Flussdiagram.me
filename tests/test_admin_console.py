import hashlib
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
import uuid

import pytest

from flussdiagramme.admin_console import AdminServer
from flussdiagramme.admin_jobs import JobManager
from flussdiagramme.admin_reports import AdminProject, JsonStream, catalogue_boxes, safe_file


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'dist-test'; site = root / 'site'
    write(site / 'manifest.json', {'rivers': [
        {'wikidata_id': 'Q1', 'name': 'Testfluss <script>', 'bbox': [10, 50, 11, 51], 'osm_relation_ids': [9],
         'artifacts': {'river_json': 'rivers/Q1/river.json', 'svg': 'rivers/Q1/Q1.svg', 'geojson': 'rivers/Q1/river.geojson'}},
        {'river_id': 'W2', 'name': 'Testsee', 'entity_kind': 'waterbody', 'bbox': [12, 52, 13, 53],
         'artifacts': {'river_json': 'waterbodies/W2/waterbody.json'}}]})
    write(site / 'rivers/Q1/river.json', {'wikidata_id': 'Q1', 'name': 'Testfluss'})
    (site / 'rivers/Q1/Q1.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    write(site / 'rivers/Q1/river.geojson', {'type': 'FeatureCollection', 'features': []})
    write(site / 'waterbodies/W2/waterbody.json', {'entity_kind': 'waterbody'})
    write(root / 'build-report.json', {'completed': True, 'rivers': [
        {'river_id': 'Q1', 'status': 'rendered'},
        {'river_id': 'Q3', 'name': 'Defekter Bach', 'status': 'error', 'error': {'message': 'Kein Hauptlauf'}},
        {'river_id': 'Q4', 'name': 'Später prüfen', 'status': 'deferred', 'message': 'Mapping ungeklärt'}]})
    write(site / 'catalogue.geojson', {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'id': 'Q3', 'bbox': [9, 49, 10, 50], 'properties': {}, 'geometry': {'type': 'LineString', 'coordinates': [[9, 49], [10, 50]]}}]})
    return AdminProject(root)


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate(): return
        time.sleep(.02)
    pytest.fail('Auftragszustand nicht rechtzeitig erreicht')


@pytest.fixture
def manager(project):
    result = JobManager(project)
    yield result
    result.close()


def test_ctrl_c_closes_server_and_jobs_even_if_pressed_again(project, tmp_path, monkeypatch, capsys):
    from flussdiagramme import admin_console

    original_close = JobManager.close
    shutdown = []

    class InterruptedServer(AdminServer):
        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            super().server_close()
            shutdown.append('server')

    def close_with_second_interrupt(self):
        os.kill(os.getpid(), signal.SIGINT)
        original_close(self)
        shutdown.append('jobs')

    original_handler = signal.getsignal(signal.SIGINT)
    monkeypatch.setattr(admin_console, 'AdminServer', InterruptedServer)
    monkeypatch.setattr(JobManager, 'close', close_with_second_interrupt)
    admin_console.main(['--output', str(project.root), '--project-root', str(tmp_path),
                        '--port', '0', '--no-browser'])

    assert shutdown == ['server', 'jobs']
    assert signal.getsignal(signal.SIGINT) == original_handler
    captured = capsys.readouterr()
    assert 'Verwaltung beendet.' in captured.out
    assert not captured.err


def test_report_identity_and_missing_geometry(project, tmp_path):
    report = tmp_path / 'review.csv'
    report.write_text('qid,name,status,reason\nQ1,Prüffluss,conflict,Widerspruch\n"Q1,Q2",Unklar,review,Keine eindeutige ID\n', encoding='utf-8')
    project.add_report(report); rows = project.filtered({'status': 'problems'})
    assert len(rows) == 4
    assert next(r for r in rows if r['identity'] == 'Q3')['bbox'] == [9, 49, 10, 50]
    assert next(r for r in rows if r['identity'] == 'Q4')['bbox'] is None
    assert next(r for r in rows if r['identity'] == 'Q1')['bbox'] == [10, 50, 11, 51]
    assert any(r['identity'] is None for r in rows)
    assert len(project.filtered({'status': 'all', 'q': 'Hauptlauf'})) == 1
    assert project.detail('object:Q1')['artifacts']['svg'].endswith('/Q1/svg')


def test_catalogue_streaming_with_small_chunks_and_nested_metadata(tmp_path):
    data = {'metadata': {'features': 'escaped "text"'}, 'features': [{'id': 'Q2', 'bbox': [1, 2, 3, 4], 'properties': {}}]}
    reader = JsonStream(io.StringIO(json.dumps(data)), chunk=1)
    reader.take('{'); assert reader.value() == 'metadata'; reader.take(':'); assert reader.value() == data['metadata']
    path = tmp_path / 'catalogue.json'; write(path, data)
    assert catalogue_boxes(path, {'Q2'}) == {'Q2': [1, 2, 3, 4]}


def test_report_labels_wikidata_properties_in_admin(project, tmp_path):
    report = tmp_path / 'review.json'
    reason = ('P3871 weicht ab. P2148 prüfen. P999999 bleibt erhalten. '
              'https://www.wikidata.org/wiki/Property:P3871')
    write(report, {'rows': [{'qid': 'Q1', 'status': 'review', 'reason': reason}]})
    project.add_report(report)
    row = next(row for row in project.filtered({'q': 'orografische seite'}) if row['source'] == report.name)
    assert row['reason'] == (
        'Orografische Seite (P3871) weicht ab. Entfernung von der Mündung (P2148) prüfen. '
        'P999999 bleibt erhalten. https://www.wikidata.org/wiki/Property:P3871'
    )
    assert row['technical_reason'] == row['details']['reason'] == reason


def test_bad_report_is_warning(project, tmp_path):
    report = tmp_path / 'bad.json'; report.write_text('broken')
    project.add_report(report); project.reload()
    assert 'bad.json' in project.warnings[0] and project.entries['Q1']


def test_path_escape_and_symlink_rejected(project, tmp_path):
    secret = tmp_path / 'secret.svg'; secret.write_text('private')
    project.entries['Q1']['artifacts']['svg'] = '../../secret.svg'
    with pytest.raises(ValueError): project.artifact('Q1', 'svg')
    (project.site / 'escape.svg').symlink_to(secret)
    with pytest.raises(ValueError): safe_file(project.site, 'escape.svg')
    with pytest.raises(ValueError): safe_file(project.site, str(secret))


def test_legacy_and_duplicate_identity(project, tmp_path):
    legacy = tmp_path / 'legacy'; write(legacy / 'manifest.json', {'rivers': []})
    assert AdminProject(legacy).site == legacy
    path = project.site / 'manifest.json'; data = json.loads(path.read_text()); data['rivers'].append(data['rivers'][0]); write(path, data)
    with pytest.raises(ValueError, match='doppelte'): project.reload()


def test_fixed_commands_and_input_validation(manager):
    for action, ident in [('svg', 'Q1'), ('tributaries', 'Q1'), ('gkz', None)]:
        job = dict(id=uuid.uuid4().hex, action=action, identity=ident, options={}); (manager.directory / job['id']).mkdir()
        command = manager.command(job)
        assert command[:2] == [sys.executable, '-m']
        if action == 'svg': assert (manager.directory / job['id'] / 'model.json').is_file()
        if action == 'tributaries': assert '--review-json' in command and '--maxlag' in command
    for action, ident, options in [('svg', 'Q1; touch /tmp/x', {}), ('svg', 'Q1', {'shell': 'x'}), ('svg', 'W2', {}), ('tributaries', 'W2', {}), ('gkz', 'Q1', {})]:
        with pytest.raises(ValueError): manager.submit(action, ident, options)


def test_real_job_persistence_and_build_unchanged(manager, monkeypatch):
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in manager.project.root.rglob('*') if p.is_file()}
    def command(job):
        path = manager.directory / job['id'] / 'preview.svg'
        return [sys.executable, '-c', f'from pathlib import Path; Path({str(path)!r}).write_text("<svg/>"); print("done")']
    monkeypatch.setattr(manager, 'command', command)
    job = manager.submit('svg', 'Q1'); wait_for(lambda: manager.jobs[job['id']]['status'] == 'completed')
    assert job['water_name'] == 'Testfluss <script>'
    assert manager.file(job['id'], 'preview.svg').read_text() == '<svg/>'
    assert 'done' in manager.file(job['id'], 'output.log').read_text()
    assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in manager.project.root.rglob('*') if p.is_file()}
    manager.close(); restored = JobManager(manager.project, manager.directory)
    try: assert restored.listing()[0]['status'] == 'completed'
    finally: restored.close()


def test_interrupted_job_not_restarted(project, tmp_path):
    directory = tmp_path / 'old-jobs'; directory.mkdir()
    job = dict(id=uuid.uuid4().hex, status='running', action='svg', identity='Q1', options={}); (directory / job['id']).mkdir()
    write(directory / 'jobs.json', {'schema_version': 1, 'build': str(project.root), 'jobs': [job]}); result = JobManager(project, directory)
    try:
        assert result.listing()[0]['status'] == 'interrupted'
        assert result.listing()[0]['water_name'] == 'Testfluss <script>'
    finally: result.close()


def test_cancellation_stops_descendants_and_queue(manager, monkeypatch):
    def command(job):
        target = manager.directory / job['id'] / 'child.pid'
        code = ('import subprocess,sys,time; from pathlib import Path; p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"]); '
                f'Path({str(target)!r}).write_text(str(p.pid)); time.sleep(60)')
        return [sys.executable, '-c', code]
    monkeypatch.setattr(manager, 'command', command)
    first = manager.submit('svg', 'Q1'); second = manager.submit('svg', 'Q1')
    pid_file = manager.directory / first['id'] / 'child.pid'; wait_for(pid_file.exists)
    child = int(pid_file.read_text()); manager.cancel(second['id']); manager.cancel(first['id'])
    wait_for(lambda: manager.jobs[first['id']]['status'] == 'cancelled')
    assert manager.jobs[second['id']]['status'] == 'cancelled'
    def stopped():
        try: return Path(f'/proc/{child}/stat').read_text().split()[2] == 'Z'
        except FileNotFoundError: return True
    wait_for(stopped)


def test_shutdown_keeps_directory_locked_until_postprocessing_is_saved(manager, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def delayed_reports(job):
        entered.set()
        assert release.wait(20)

    monkeypatch.setattr(manager, 'command', lambda job: [sys.executable, '-c', 'pass'])
    monkeypatch.setattr(manager, '_reports', delayed_reports)
    active = manager.submit('gkz')['id']
    assert entered.wait(5)
    queued = manager.submit('gkz')['id']
    shutdown = threading.Thread(target=manager.close)
    shutdown.start()
    try:
        wait_for(lambda: manager.jobs[queued]['status'] == 'cancelled')
        # Hold the worker beyond the old five-second shutdown timeout.
        shutdown.join(timeout=5.2)
        assert shutdown.is_alive() and manager.thread.is_alive()
        with pytest.raises(ValueError, match='bereits'):
            JobManager(manager.project, manager.directory)
    finally:
        release.set()
        shutdown.join(timeout=5)
    assert not shutdown.is_alive() and not manager.thread.is_alive()
    saved = json.loads((manager.directory / 'jobs.json').read_text())
    jobs = {job['id']: job for job in saved['jobs']}
    assert jobs[active]['status'] == 'completed' and jobs[active]['finished']
    assert jobs[queued]['status'] == 'cancelled' and jobs[queued]['finished']
    reopened = JobManager(manager.project, manager.directory)
    try:
        assert reopened.jobs[active]['status'] == 'completed'
        assert reopened.jobs[queued]['status'] == 'cancelled'
    finally:
        reopened.close()


def test_directory_locks(manager):
    with pytest.raises(ValueError, match='bereits'): JobManager(manager.project, manager.directory)
    with pytest.raises(ValueError, match='außerhalb'): JobManager(manager.project, manager.project.root / 'jobs')


@pytest.fixture
def http(manager):
    server = AdminServer(manager.project, manager, 0); thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    def call(path, body=None, headers=None):
        connection = HTTPConnection('127.0.0.1', server.server_port)
        connection.request('GET' if body is None else 'POST', path, body=json.dumps(body) if body is not None else None, headers=headers or {})
        response = connection.getresponse(); result = (response.status, dict(response.getheaders()), response.read()); connection.close(); return result
    yield server, call
    server.shutdown(); server.server_close(); thread.join()


def test_http_api_and_svg_policy(http):
    server, call = http
    code, headers, body = call('/'); assert code == 200 and server.token.encode() in body
    assert headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'
    assert "connect-src 'self' http://127.0.0.1:8111/load_object;" in headers['Content-Security-Policy']
    assert 'img-src \'self\' data: https://tile.openstreetmap.org' in headers['Content-Security-Policy']
    code, _, body = call('/api/records?status=problems&limit=1'); data = json.loads(body)
    assert code == 200 and data['total'] == 2 and len(data['rows']) == 1
    code, _, body = call('/api/map?status=problems&bounds=0,40,20,60&zoom=6')
    assert code == 200 and sum(f['properties']['count'] for f in json.loads(body)['features']) == 1
    code, headers, _ = call('/artifact/Q1/svg'); assert code == 200 and headers['Content-Security-Policy'].startswith('sandbox;')
    assert headers['Referrer-Policy'] == 'no-referrer'
    assert call('/artifact/Q1/../../secret')[0] == 400
    assert call('/assets/../admin_console.py')[0] == 404


def test_http_cross_origin_and_rebinding_rejected(http):
    server, call = http; body = {'action': 'svg', 'identity': 'Q1'}
    assert call('/api/summary', headers={'Host': 'attacker.example'})[0] == 403
    assert call('/api/jobs', body, {'Content-Type': 'application/json'})[0] == 403
    assert call('/api/jobs', body, {'Content-Type': 'application/json', 'X-CSRF-Token': server.token, 'Origin': 'https://attacker.example'})[0] == 403
    assert call('/api/jobs', body, {'Content-Type': 'text/plain', 'X-CSRF-Token': server.token})[0] == 400


def test_http_authorized_job_and_log(http, monkeypatch):
    server, call = http; monkeypatch.setattr(server.jobs, 'command', lambda job: [sys.executable, '-c', 'print("ok")'])
    code, _, body = call('/api/jobs', {'action': 'svg', 'identity': 'Q1'}, {'Content-Type': 'application/json', 'X-CSRF-Token': server.token, 'Origin': server.origin})
    assert code == 202
    job = json.loads(body); wait_for(lambda: server.jobs.jobs[job['id']]['status'] == 'completed')
    code, _, body = call(f'/job/{job["id"]}/output.log'); assert code == 200 and b'ok' in body
    assert call(f'/job/{job["id"]}/model.json')[0] == 400


def test_export_stays_active_until_report_registration_succeeds(manager, monkeypatch):
    observed = []

    def fail_registration(job):
        observed.append(manager.listing()[0])
        raise ValueError('Prüfbericht konnte nicht registriert werden')

    monkeypatch.setattr(manager, 'command', lambda job: [sys.executable, '-c', 'pass'])
    monkeypatch.setattr(manager, '_reports', fail_registration)
    job = manager.submit('tributaries', 'Q1')
    wait_for(lambda: manager.jobs[job['id']].get('finished'))
    pending, = observed
    assert pending['status'] == 'running' and pending['returncode'] == 0
    assert 'finished' not in pending and 'review_source' not in pending
    result, = manager.listing()
    assert result['status'] == 'failed' and 'Prüfbericht' in result['error']


def test_export_job_registers_machine_readable_review(manager, monkeypatch):
    from flussdiagramme.admin_console import public

    old = manager.directory / '2026-12-10T09:00:00.000000Z' / 'review.json'
    write(old, {'rows': [{'name': 'Alter Prüfbericht', 'status': 'review'}]})
    manager.project.add_report(old)

    def command(job):
        target = manager.directory / job['id'] / 'review.json'
        data = json.dumps({'schema_version': 1, 'rows': [{'qid': 'Q1', 'name': 'Prüfung', 'status': 'review', 'reason': 'Neue Prüfung', 'osm': {'object_type': 'relation', 'osm_id': 42}}]})
        return [sys.executable, '-c', f'from pathlib import Path; Path({str(target)!r}).write_text({data!r})']
    monkeypatch.setattr(manager, 'command', command)
    job = manager.submit('tributaries', 'Q1')
    wait_for(lambda: manager.jobs[job['id']].get('finished'))
    assert manager.jobs[job['id']]['status'] == 'completed'
    rows = manager.project.filtered({'q': 'Neue Prüfung', 'status': 'problems'})
    assert len(rows) == 1 and rows[0]['bbox'] == [10, 50, 11, 51]
    listing = next(item for item in manager.listing() if item['id'] == job['id'])
    source = listing['review_source']
    assert source == f"{job['id']}/review.json"
    matching = manager.project.filtered({'source': source, 'status': 'all'})
    assert [row['name'] for row in matching] == ['Prüfung']
    assert public(matching[0])['osm_identifier'] == 'OSM relation/42'


def test_native_build_lock_prevents_job_start(manager, monkeypatch):
    import fcntl
    path = manager.project.root / '.native-build.lock'
    with path.open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monkeypatch.setattr(manager, 'command', lambda job: pytest.fail('Locked build was read'))
        job = manager.submit('svg', 'Q1')
        wait_for(lambda: manager.jobs[job['id']].get('finished'))
        assert manager.jobs[job['id']]['status'] == 'failed'
        assert 'verändert' in manager.jobs[job['id']]['error']


def test_job_history_cannot_be_reused_for_another_build(project, tmp_path):
    directory = tmp_path / 'wrong-jobs'; directory.mkdir()
    write(directory / 'jobs.json', {'schema_version': 1, 'build': '/another/build', 'jobs': []})
    with pytest.raises(ValueError): JobManager(project, directory)
    write(directory / 'jobs.json', {'schema_version': 1, 'build': str(project.root), 'jobs': []})
    result = JobManager(project, directory)
    result.close()


def test_unknown_json_report_shape_and_incomplete_build_are_visible(project, tmp_path):
    report = tmp_path / 'bad.json'; write(report, 'not a report')
    project.add_report(report); project.reload()
    assert project.warnings and project.entries
    write(project.root / 'build-report.json', {'completed': False, 'rivers': []})
    project.reload()
    assert any('nicht vollständig' in warning for warning in project.warnings)


def test_map_cluster_keeps_highest_severity(http, tmp_path):
    server, call = http
    report = tmp_path / 'conflicts.csv'
    report.write_text('qid,name,status,reason\nQ1,Konflikt,conflict,Widerspruch\n')
    server.project.add_report(report)
    code, _, body = call('/api/map?status=all&bounds=0,40,20,60&zoom=6')
    assert code == 200
    clusters = [f['properties'] for f in json.loads(body)['features']]
    assert any(p['count'] == 2 and p['status'] == 'conflict' and p['name'] == 'Konflikt' for p in clusters)


def test_partial_job_outputs_are_not_offered_as_finished(manager, monkeypatch):
    def command(job):
        path = manager.directory / job['id'] / 'preview.svg'
        return [sys.executable, '-c', f'from pathlib import Path; import time; Path({str(path)!r}).write_text("partial"); time.sleep(60)']
    monkeypatch.setattr(manager, 'command', command)
    job = manager.submit('svg', 'Q1')
    wait_for(lambda: (manager.directory / job['id'] / 'preview.svg').exists())
    assert manager.listing()[0]['files'] == []
    with pytest.raises(ValueError, match='Abschluss'): manager.file(job['id'], 'preview.svg')
    manager.cancel(job['id'])


@pytest.mark.parametrize('ident', ['W53045699', 'R42', 'Q42'])
@pytest.mark.parametrize('waterbody_first', [False, True])
def test_watercourse_and_waterbody_sharing_identity(project, tmp_path, ident, waterbody_first):
    """Native publication appends waterbodies to the river manifest (Schloßgraben)."""
    river = {'river_id': ident, 'name': 'Schloßgraben', 'bbox': [12, 51, 13, 52],
             'artifacts': {kind: f'rivers/{ident}/{kind}.json' for kind in ('river_json', 'svg', 'geojson')}}
    water = {'river_id': ident, 'name': 'Schloßgraben', 'entity_kind': 'waterbody',
             'bbox': [12, 51, 12.5, 51.5],
             'artifacts': {kind: f'waterbodies/{ident}/{kind}.json' for kind in ('river_json', 'svg', 'geojson')}}
    write(project.site / 'manifest.json', {'rivers': [water, river] if waterbody_first else [river, water]})
    write(project.root / 'build-report.json', {'rivers': [{'river_id': ident, 'status': 'error', 'message': 'Flussfehler'}]})
    for entry in (river, water):
        for kind, relative in entry['artifacts'].items():
            write(project.site / relative, {'kind': entry.get('entity_kind', 'river'), 'artifact': kind})
    project.reload()
    river_detail = project.detail('object:' + ident)
    water_detail = project.detail('object:waterbody:' + ident)
    assert len(project.rows) == 2
    assert river_detail['identity'] == water_detail['identity'] == ident
    assert river_detail['status'] == 'error' and water_detail['status'] == 'published'
    assert river_detail['bbox'] == river['bbox'] and water_detail['bbox'] == water['bbox']
    for detail, kind in ((river_detail, 'river'), (water_detail, 'waterbody')):
        for artifact, url in detail['artifacts'].items():
            reference = url.split('/')[2]
            assert json.loads(project.artifact(reference, artifact).read_text())['kind'] == kind
    report = tmp_path / 'typed-review.json'
    write(report, [{'river_id': ident, 'reason': 'Flussprüfung'},
                   {'river_id': ident, 'entity_kind': 'waterbody', 'reason': 'Seeprüfung'}])
    project.add_report(report); project.reload()
    assert project.detail('report:0:0')['artifacts'] == river_detail['artifacts']
    assert project.detail('report:0:1')['artifacts'] == water_detail['artifacts']
    jobs = JobManager(project)
    try:
        job = dict(id=uuid.uuid4().hex, action='svg', identity=ident, options={})
        (jobs.directory / job['id']).mkdir()
        jobs.command(job)
        assert json.loads((jobs.directory / job['id'] / 'model.json').read_text())['kind'] == 'river'
        water_job = dict(id=uuid.uuid4().hex, action='svg', identity='waterbody:' + ident, options={})
        (jobs.directory / water_job['id']).mkdir()
        command = jobs.command(water_job)
        assert 'flussdiagramme.admin_svg' in command
        assert 'flussdiagramme.cli' not in command
        directory = jobs.directory / water_job['id']
        assert json.loads((directory / 'model.json').read_text())['kind'] == 'waterbody'
        assert json.loads((directory / 'geometry.geojson').read_text())['kind'] == 'waterbody'
        assert json.loads((jobs.directory / job['id'] / 'model.json').read_text())['kind'] == 'river'
    finally:
        jobs.close()


def test_waterbody_catalogue_and_review_keep_their_type(project, tmp_path):
    path = project.site / 'manifest.json'; data = json.loads(path.read_text())
    data['rivers'][1].pop('bbox'); write(path, data)
    write(project.site / 'catalogue.geojson', {'features': [
        {'id': 'W2', 'bbox': [1, 2, 3, 4], 'properties': {}},
        {'id': 'W2', 'bbox': [5, 6, 7, 8], 'properties': {'entity_kind': 'waterbody'}}]})
    report = tmp_path / 'review.json'; write(report, [{'river_id': 'W2', 'reason': 'Nur See vorhanden'}])
    project.add_report(report); project.reload()
    assert project.detail('object:waterbody:W2')['bbox'] == [5, 6, 7, 8]
    assert project.detail('report:0:0')['bbox'] == [5, 6, 7, 8]
    assert project.detail('report:0:0')['artifacts']['river_json'] == '/artifact/waterbody:W2/river_json'


@pytest.mark.parametrize('kind', ['river', 'waterbody'])
def test_duplicate_same_type_has_specific_error(project, kind):
    entry = {'river_id': 'W53045699', 'entity_kind': kind, 'artifacts': {}}
    write(project.site / 'manifest.json', {'rivers': [entry, entry]})
    with pytest.raises(ValueError, match=r'doppelte Gewässerkennung.*W53045699.*Eintrag 2'):
        project.reload()


def test_invalid_manifest_identity_has_specific_error(project):
    write(project.site / 'manifest.json', {'rivers': [{'river_id': 'invalid', 'artifacts': {}}]})
    with pytest.raises(ValueError, match=r'Eintrag 1.*invalid'):
        project.reload()


def test_http_artifacts_with_same_osm_identity(http):
    server, call = http; project = server.project
    path = project.site / 'manifest.json'; data = json.loads(path.read_text())
    data['rivers'].append({'river_id': 'Q1', 'entity_kind': 'waterbody',
        'name': 'See', 'artifacts': {'river_json': 'waterbodies/Q1/waterbody.json'}})
    write(path, data); write(project.site / 'waterbodies/Q1/waterbody.json', {'entity_kind': 'waterbody'})
    code, _, body = call('/api/records?status=all')
    assert code == 200 and len([r for r in json.loads(body)['rows'] if r['identity'] == 'Q1']) == 2
    code, _, body = call('/api/object?key=object:waterbody:Q1')
    assert code == 200
    water = json.loads(body)
    code, _, body = call(water['artifacts']['river_json'])
    assert code == 200 and json.loads(body)['entity_kind'] == 'waterbody'
    code, _, body = call('/artifact/Q1/river_json')
    assert code == 200 and json.loads(body)['name'] == 'Testfluss'



def test_failed_qid_uses_catalogue_osm_objects_even_with_known_bounds(project):
    # Synthetic fixture for the Q20826111 failure shape; no published model exists.
    write(project.root / 'build-report.json', {'rivers': [{
        'river_id': 'Q20826111', 'status': 'error', 'bbox': [1, 2, 3, 4],
        'facts': {'osm_way_ids': [101]},
        'error': {'phase': 'main_path', 'message': 'No main-river edges were found'},
        'diagnostics': {'selected_main_way_ids': [101]}}]})
    write(project.site / 'catalogue.geojson', {'features': [{
        'id': 'Q20826111', 'properties': {
            'wikidata_id': 'Q20826111', 'name': 'Prüfbach',
            'osm_relation_ids': [99, 99, -1, True, 'invalid'],
            'osm_way_ids': [102]}}]})
    project.reload()
    detail = project.detail('object:Q20826111')
    assert detail['entry']['osm_relation_ids'] == [99]
    assert detail['entry']['osm_way_ids'] == [101, 102]
    assert detail['bbox'] == [1, 2, 3, 4]
    assert detail['name'] == 'Prüfbach'
    assert detail['artifacts'] == {}
    assert detail['reason'] == 'Kein nutzbarer Hauptlauf gefunden'
    assert 'geladenen Daten' in detail['explanation']
    assert detail['technical_reason'] == 'No main-river edges were found'
    assert detail['details']['diagnostics']['selected_main_way_ids'] == [101]
    assert project.filtered({'q': 'No main-river edges', 'status': 'problems'})


def test_failed_osm_only_identity_links_without_manifest_or_catalogue(project):
    write(project.root / 'build-report.json', {'rivers': [
        {'river_id': 'R987', 'status': 'error', 'message': 'Unbekannter Fehler'},
        {'river_id': 'W654', 'status': 'error', 'facts': {'osm_node_ids': [12, 12, 0]}}]})
    (project.site / 'catalogue.geojson').unlink()
    project.reload()
    relation = project.detail('object:R987')
    assert relation['entry']['osm_relation_ids'] == [987]
    assert relation['reason'] == 'Unbekannter Fehler'
    assert relation['explanation'] is None
    way = project.detail('object:W654')
    assert way['entry']['osm_way_ids'] == [654]
    assert way['entry']['osm_node_ids'] == [12]


def test_qid_never_becomes_an_osm_id(project):
    project.reload()
    detail = project.detail('object:Q4')
    assert all(detail['entry'][key] == [] for key in ('osm_relation_ids', 'osm_way_ids', 'osm_node_ids'))


def test_catalogue_osm_objects_keep_waterbody_namespace(project, tmp_path):
    write(project.site / 'catalogue.geojson', {'features': [
        {'id': 'Q3', 'bbox': [1, 2, 3, 4], 'properties': {'osm_relation_ids': [123]}},
        {'id': 'Q3', 'properties': {'entity_kind': 'waterbody', 'osm_relation_ids': [456]}}]})
    project.reload()
    assert project.detail('object:Q3')['entry']['osm_relation_ids'] == [123]
    report = tmp_path / 'water-review.json'
    write(report, [{'river_id': 'Q3', 'entity_kind': 'waterbody', 'reason': 'Prüfen'}])
    project.add_report(report); project.reload()
    assert project.detail('report:0:0')['entry']['osm_relation_ids'] == [456]


def test_review_ids_merge_build_facts_and_explicit_csv_fields(project, tmp_path):
    write(project.root / 'build-report.json', {'rivers': [
        {'river_id': 'Q3', 'status': 'error', 'facts': {'osm_relation_ids': [44]}}]})
    report = tmp_path / 'objects.csv'
    report.write_text('qid,osm_way_ids,reason\nQ3,"[55, 55, -1]",Prüfen\n', encoding='utf-8')
    project.add_report(report); project.reload()
    detail = project.detail('report:0:0')
    assert detail['entry']['osm_relation_ids'] == [44]
    assert detail['entry']['osm_way_ids'] == [55]


def test_http_failed_object_exposes_osm_links_and_explanation(http):
    server, call = http
    write(server.project.root / 'build-report.json', {'rivers': [{
        'river_id': 'Q20826111', 'status': 'error',
        'osm_relation_ids': [99],
        'message': 'No main-river edges were found'}]})
    code, _, body = call('/api/object?key=object:Q20826111')
    detail = json.loads(body)
    assert code == 200
    assert detail['entry']['osm_relation_ids'] == [99]
    assert detail['reason'] == 'Kein nutzbarer Hauptlauf gefunden'
    assert detail['technical_reason'] == 'No main-river edges were found'


def test_redirect_warning_is_visible_with_exact_osm_object_and_correction(project, tmp_path):
    path = tmp_path / 'redirect-review.json'
    write(path, [{'river_id': 'Q89820404', 'wikidata_id': 'Q89820404', 'status': 'warning',
        'reason': 'wikidata_redirect', 'canonical_wikidata_id': 'Q35654791',
        'wikidata_redirects': '{"Q89820404":"Q35654791"}',
        'explanation': 'Bestätigte Wikidata-Weiterleitung: Q89820404 → Q35654791.',
        'action': 'OSM-Relation 3809684: wikidata=Q89820404 durch wikidata=Q35654791 ersetzen.',
        'osm_objects': 'relation/3809684'}])
    project.add_report(path)
    rows = project.filtered({'status': 'problems'})
    warning = next(r for r in rows if r['status'] == 'warning')
    detail = project.detail(warning['key'])
    assert detail['entry']['osm_relation_ids'] == [3809684]
    assert 'Q89820404 → Q35654791' in detail['reason']
    assert 'ersetzen' in detail['reason']
    assert detail['details']['canonical_wikidata_id'] == 'Q35654791'
    assert len(project.filtered({'status': 'warning'})) == 1


def test_loads_and_groups_catchment_findings_without_requiring_manual_report(project):
    report = project.site / 'catchments-report.json'
    write(report, {'schema_version': 1, 'rivers': [
        {'river_id': 'Q1', 'status': 'review', 'reason': 'official_name_mismatch',
         'gkz': '482', 'original_osm_codes': ['DE:482'], 'official_name': 'Anderer Bach'},
        {'river_id': 'Q5', 'status': 'error', 'reason': 'Geometry error'},
        {'river_id': 'Q6', 'status': 'review', 'reason': 'missing_or_conflicting_osm_code'},
        {'river_id': 'Q7', 'status': 'review', 'reason': 'missing_or_conflicting_osm_code',
         'original_osm_codes': ['DE:11', '22']},
        {'river_id': 'Q8', 'status': 'imported', 'reason': 'exact_osm_code_and_named_official_gwz',
         'gkz': '4821', 'original_osm_codes': ['DE:4821']},
    ]})
    rows = {r['identity']: r for r in project.filtered({'status': 'problems'})
            if r['source'].startswith('Einzugsgebiete')}
    assert set(rows) == {'Q1', 'Q5', 'Q7', 'Q8'}
    assert rows['Q1']['source'] == 'Einzugsgebiete · Name weicht vom amtlichen Bestand ab'
    assert 'DE:482' in rows['Q1']['reason']
    assert rows['Q1']['osm']['osm_relation_ids'] == [9]
    assert project.filtered({'source': rows['Q5']['source']}) == [rows['Q5']]
    assert project.detail(rows['Q1']['key'])['details']['official_name'] == 'Anderer Bach'
    assert rows['Q8']['status'] == 'warning'
    report.unlink()
    assert not project.filtered({'source': rows['Q5']['source']})


def test_tributary_export_job_passes_confirm_missing_and_source_dates(manager):
    options = {
        'recursive': True,
        'confirm_missing': True,
        'osm_retrieved': '2026-12-10',
        'diagram_retrieved': '2026-12-11',
    }
    manager.validate('tributaries', 'Q1', options)
    command = manager.command(dict(id=uuid.uuid4().hex, action='tributaries',
                                   identity='Q1', options=options))
    assert '--recursive' in command
    assert command[-1] == '--confirm-missing'
    assert command[command.index('--osm-retrieved') + 1] == '2026-12-10'
    assert command[command.index('--diagram-retrieved') + 1] == '2026-12-11'
    for invalid in ({'confirm_missing': 'yes'}, {'osm_retrieved': '2026-02-29'}):
        with pytest.raises(ValueError):
            manager.validate('tributaries', 'Q1', invalid)
    with pytest.raises(ValueError):
        manager.validate('gkz', None, {'confirm_missing': True})


def test_review_connection_osm_links_are_available_in_admin(project, tmp_path):
    report = tmp_path / 'review.json'
    write(report, {'rows': [{
        'name': 'Steimker Bach – Zufluss zu Neile', 'status': 'review', 'qid': '',
        'osm': {'object_type': 'relation', 'osm_id': 42, 'way_ids': [300, 301],
                'confluence_node_id': 5},
    }]})
    project.add_report(report)
    row = next(row for row in project.filtered({'status': 'all'}) if row['source'] == report.name)
    detail = project.detail(row['key'])
    assert detail['entry']['osm_relation_ids'] == [42]
    assert detail['entry']['osm_way_ids'] == [300, 301]
    assert detail['entry']['osm_node_ids'] == [5]


def test_new_export_replaces_old_review_and_keeps_archive(manager, monkeypatch):
    def command(job):
        target = manager.directory / job['id'] / 'review.json'
        data = json.dumps({'rows': [{'qid': 'Q1', 'status': 'review', 'name': job['id']}]})
        return [sys.executable, '-c', f'from pathlib import Path; Path({str(target)!r}).write_text({data!r})']

    monkeypatch.setattr(manager, 'command', command)
    old = manager.submit('tributaries', 'Q1')['id']
    wait_for(lambda: manager.jobs[old].get('finished'))
    latest = manager.submit('tributaries', 'Q1')['id']
    wait_for(lambda: manager.jobs[latest].get('finished'))
    monkeypatch.setattr(manager, 'command', lambda job: [sys.executable, '-c', 'raise SystemExit(1)'])
    failed = manager.submit('tributaries', 'Q1')['id']
    wait_for(lambda: manager.jobs[failed].get('finished'))

    listing = manager.listing()
    assert [job['id'] for job in listing] == [failed, latest, old]
    assert listing[1]['review_source'] == f'{latest}/review.json'
    assert listing[2]['superseded_export']
    assert 'review_source' not in listing[2]
    assert manager.file(old, 'review.json').is_file()
    rows = manager.project.filtered({'status': 'all'})
    assert [row['name'] for row in rows if row['source'].endswith('/review.json')] == [latest]


@pytest.mark.parametrize('category,label', [
    ('incomplete_extract', 'Unvollständiger Datenausschnitt'),
    ('unsupported_waterway', 'Nicht unterstützter Gewässertyp'),
])
def test_main_course_category_in_admin_report(project, category, label):
    message = 'No main-river edges were found'
    write(project.root / 'build-report.json', {'rivers': [{
        'river_id': 'Q1644', 'status': 'error',
        'error': {'phase': 'start', 'category': category, 'message': message}}]})
    project.reload()
    detail = project.detail('object:Q1644')
    assert detail['reason'] == label
    assert detail['technical_reason'] == message
    assert project.filtered({'q': label, 'status': 'problems'})


def test_disconnected_main_relation_links_from_manifest(project):
    finding = dict(code='disconnected_main_relation', message='Getrennter Hauptlauf',
                   object_type=None, osm_id=None, details=None)
    write(project.root / 'build-report.json', {'rivers': [
        {'river_id': 'Q1', 'status': 'ok', 'qa': {'findings': [
            finding, dict(finding, details={'relation_ids': [42]}),
            dict(finding, code='other')]}},
        {'river_id': 'Q3', 'status': 'error', 'qa': {'findings': [finding]}},
    ]})
    rows = project.qa_page({})['rows']
    assert [row['details'] for row in rows] == [{'relation_ids': [9]}, {'relation_ids': [42]}, None, None]


def test_qa_pages_stream_both_sources_and_refresh(http, monkeypatch):
    from flussdiagramme import admin_reports

    server, call = http
    report = server.project.root / 'build-report.json'
    code, _, body = call('/assets/osm-editor.js')
    assert code == 200 and b'josmRemoteUrl' in body
    finding = dict(code='missing_water_type', severity='warning', message='Gewässertyp fehlt',
                   object_type='way', osm_id=42, wikidata_id='W42', details={'natural': 'water'})
    write(report, {'structural_qa': {'findings': [finding]},
                   'rivers': [{'river_id': 'Q1', 'status': 'ok', 'qa': {'findings': [
                       dict(code='broken', severity='error', message='Fehler am Zulauf'),
                       dict(code='other', severity='warning', message='Zweiter Hinweis')]}}]})
    read = admin_reports.read_json

    def without_report(path):
        assert path != report
        return read(path)

    monkeypatch.setattr(admin_reports, 'read_json', without_report)

    def page(params):
        code, _, body = call('/api/qa?' + params)
        assert code == 200
        return json.loads(body)

    first = page('limit=1')
    assert first['total'] == 3 and len(first['rows']) == 1
    assert first['codes'] == {'broken': 1, 'other': 1, 'missing_water_type': 1}
    assert first['rows'][0]['details'] == {'natural': 'water'}
    assert page('offset=1&limit=1')['rows'][0]['identity'] == 'Q1'
    assert page('source=structure&q=42')['total'] == 1
    assert page('source=model&severity=error&code=broken&q=TESTFLUSS+zulauf')['total'] == 1
    assert page('severity=warning&code=broken')['total'] == 0
    assert page('code=%27%20OR%201=1')['total'] == 0
    write(report, {'qa': {'findings': [finding]}, 'rivers': []})
    assert page('')['total'] == 1
    report.unlink()
    assert page('')['total'] == 0


def test_qa_links_counts_and_map_follow_open_findings(http, tmp_path):
    server, call = http
    report = server.project.root / 'build-report.json'
    write(report, {'structural_qa': {'findings': [
        dict(wikidata_id='Q1', code='structure', message='Struktur prüfen', severity='warning'),
        dict(wikidata_id='W2', code='missing_water_type', message='See prüfen'),
        dict(wikidata_id='W99', code='unknown', message='Ohne Objekt')]},
        'rivers': [dict(river_id='Q1', status='ok', qa={'findings': [
            dict(code='direction', severity='error', message='Richtung prüfen')]}),
            dict(river_id='Q10', status='error', qa={'findings': [
                dict(code='other', severity='info', message='Hinweis')]})]})
    extra = tmp_path / 'more.csv'
    extra.write_text('qid,name,status,reason\nQ1,Testfluss,review,Prüfen\n')
    server.project.add_report(extra)

    def get(path):
        status, _, body = call('/api/' + path)
        assert status == 200
        return json.loads(body)

    def change(action, page, index=0):
        payload = dict(revision=page['revision'], id=page['rows'][index]['id'])
        assert call('/api/qa/' + action, payload, {
            'Content-Type': 'application/json', 'X-CSRF-Token': server.token})[0] == 200

    page = get('qa?entry_id=Q1')
    assert page['codes'] == {'structure': 1, 'direction': 1}
    assert get('records?status=all&key=object:Q1')['total'] == 1
    assert get('map?status=all&key=object:Q1')['features'][0]['properties']['count'] == 1
    assert all(r['mapped'] and r['build_status'] == 'ok' for r in page['rows'])
    assert get('qa?entry_id=waterbody:W2')['rows'][0]['build_status'] == 'published'
    assert not get('qa?entry_id=Q10')['rows'][0]['mapped']
    assert 'entry_id' not in get('qa?code=unknown')['rows'][0]
    assert get('records?status=qa')['total'] == 3
    assert get('records?status=qa_info')['total'] == 1
    assert get('records?status=qa_warning')['total'] == 2
    assert get('summary')['problems'] == get('records?status=problems')['total'] == 4
    expected = {'error': 1, 'warning': 1}
    assert get('records?status=qa_error')['rows'][0]['qa_counts'] == expected
    assert get('object?key=object:Q1')['qa_counts'] == expected
    cluster = next(f['properties'] for f in get('map?status=all')['features'] if f['properties']['count'] == 2)
    assert cluster['qa_counts'] == expected
    change('done', page)
    assert get('object?key=object:Q1')['qa_counts'] == {'error': 1}
    change('hide', page, 1)
    assert not get('map?status=qa_error')['features']
    assert get('summary')['problems'] == 3
    server.project.stamp = None
    assert get('records?status=qa_error')['total'] == 0
    change('unhide', get('qa?view=hidden&entry_id=Q1'))
    assert get('map?status=qa_error')['features'][0]['properties']['qa_counts'] == {'error': 1}


def test_qa_separates_waterbody_and_watercourse_with_shared_identity(project):
    write(project.root / 'build-report.json', {'rivers': [
        dict(river_id='W2', entity_kind=kind, status='ok', qa={'findings': [
            dict(code=kind, message='Prüfen', severity=severity)]})
        for kind, severity in [('river', 'error'), ('waterbody', 'info')]]})
    assert project.detail('object:W2')['qa_counts'] == {'error': 1}
    assert project.detail('object:waterbody:W2')['qa_counts'] == {'info': 1}
    assert project.qa_page({'entry_id': 'waterbody:W2'})['codes'] == {'waterbody': 1}


def test_qa_done_only_hides_one_finding_until_report_replacement(http):
    server, call = http
    report = server.project.root / 'build-report.json'
    finding = dict(code='broken', message='Zulauf prüfen')
    write(report, {'qa': {'findings': [finding, finding]}, 'rivers': []})
    original = report.read_bytes()
    headers = {'Content-Type': 'application/json', 'X-CSRF-Token': server.token}

    def page():
        return json.loads(call('/api/qa?code=broken&q=Zulauf&limit=1')[2])

    first = page()
    body = dict(revision=first['revision'], id=first['rows'][0]['id'])
    assert call('/api/qa/done', body)[0] == 403
    assert call('/api/qa/done', dict(body, id=True), headers)[0] == 400
    assert call('/api/qa/done', body, headers)[0] == 200
    assert call('/api/qa/done', body, headers)[0] == 200
    assert report.read_bytes() == original
    server.project.stamp = None
    remaining = page()
    assert remaining['total'] == remaining['codes']['broken'] == 1
    assert remaining['rows'][0]['id'] != body['id']
    restarted = AdminProject(server.project.root)
    restarted.set_qa_state(server.jobs.directory / 'qa-done.json')
    assert restarted.qa_page({})['rows'] == remaining['rows']
    replacement = report.with_suffix('.new')
    replacement.write_bytes(original)
    os.utime(replacement, ns=(report.stat().st_atime_ns, report.stat().st_mtime_ns))
    replacement.replace(report)
    assert call('/api/qa/done', body, headers)[0] == 409
    assert page()['total'] == 2


def test_permanent_qa_list_survives_rebuild_and_allows_editing(http):
    server, call = http
    report = server.project.root / 'build-report.json'
    headers = {'Content-Type': 'application/json', 'X-CSRF-Token': server.token}
    finding = dict(code='zulauf', message='Zulauf prüfen', object_type='way', osm_id=12,
                   details={'ids': [1, 2], 'reason': 'test'})
    model = dict(code='ablauf', message='Ablauf prüfen', severity='error')

    def build(structure, models):
        replacement = report.with_suffix('.new')
        write(replacement, {'structural_qa': {'findings': structure},
                            'rivers': [dict(river_id='Q1', status='ok', qa=dict(findings=models))]})
        replacement.replace(report)

    def page(params=''):
        code, _, data = call('/api/qa?' + params)
        assert code == 200
        return json.loads(data)

    def change(action, data, index=0, **extra):
        body = dict(revision=data['revision'], id=data['rows'][index]['id'], **extra)
        return call('/api/qa/' + action, body, headers)[0]

    build([finding, dict(finding, osm_id=13), finding], [model])
    original = report.read_bytes()
    first = page()
    assert change('hide', first) == 200
    assert change('hide', first, 3) == 200
    assert change('done', first, 1) == 200
    assert page()['total'] == 1
    assert page()['rows'][0]['id'] == first['rows'][2]['id']
    hidden = page('view=hidden')
    assert [row['code'] for row in hidden['rows']] == ['ablauf', 'zulauf']
    assert hidden['codes'] == {'ablauf': 1, 'zulauf': 1}
    assert page('view=hidden&limit=1&offset=1')['rows'][0]['osm_id'] == 12
    assert page('view=hidden&source=model&code=ablauf&severity=error&q=pr%C3%BCfen')['total'] == 1
    assert change('note', hidden, 1, note='x' * 501) == 400
    assert change('note', hidden, 1, note='Vor Ort geprüft') == 200
    assert report.read_bytes() == original

    build([dict(finding, osm_id=13), dict(finding, details={'reason': 'test', 'ids': [1, 2]}),
           dict(finding, details={'ids': [3]})], [])
    assert change('hide', first, 1) == 409
    assert [row['osm_id'] for row in page()['rows']] == [13, 12]
    hidden = page('view=hidden')
    assert [row['present'] for row in hidden['rows']] == [False, True]
    assert hidden['rows'][1]['note'] == 'Vor Ort geprüft'
    restarted = AdminProject(server.project.root)
    restarted.set_qa_state(server.jobs.directory / 'qa-done.json')
    assert restarted.qa_page({'view': 'hidden'}) == hidden
    assert change('unhide', hidden) == 200
    assert page()['total'] == 2
    assert change('unhide', hidden, 1) == 200
    assert page()['total'] == 3
    assert page('view=hidden')['total'] == 0
    build([finding], [model])
    assert page()['total'] == 2


def test_sandboxed_diagram_inlines_verified_stylesheet(http):
    server, call = http
    site = server.project.site
    css = b'text{fill:blue}'
    name = 'diagram-' + hashlib.sha256(css).hexdigest()[:16] + '.css'
    (site / name).write_bytes(css)
    target = site / 'rivers/Q1/Q1.svg'
    target.write_text(f'<?xml-stylesheet type="text/css" href="../../{name}"?>\n'
                      '<svg xmlns="http://www.w3.org/2000/svg"><!--diagram-style--></svg>')
    code, headers, body = call('/artifact/Q1/svg')
    assert code == 200 and headers['Content-Security-Policy'].startswith('sandbox;')
    assert b'<style>text{fill:blue}</style>' in body and b'xml-stylesheet' not in body
    assert b'<!--diagram-style-->' in target.read_bytes()
    (site / name).write_bytes(b'changed')
    assert call('/artifact/Q1/svg')[0] == 400


def test_streamed_admin_start_and_detail_lifetime(project, tmp_path, monkeypatch):
    from flussdiagramme import admin_jobs, admin_reports

    manifest = project.site / 'manifest.json'
    report = project.root / 'build-report.json'
    data = json.loads(manifest.read_text())
    data['rivers'][0]['unused'] = 'x' * 100000
    write(manifest, data)
    diagnosis = {'river_id': 'Q1', 'status': 'ok', 'diagnostics': {'name': 'Mündung', 'ids': list(range(2000))}}
    failed = {'river_id': 'Q3', 'status': 'error', 'message': 'Fehler'}
    write(report, {'rivers': [diagnosis, failed], 'admin_updates': [
        {'preview_job': 'old', 'published': 'now', 'unused': 'unused'}]})
    state = tmp_path / 'jobs'
    write(state / 'jobs.json', dict(schema_version=1, build=str(project.root), jobs=[]))
    original = admin_reports.read_json

    def guard(path):
        assert path not in (report, manifest)
        return original(path)

    monkeypatch.setattr(admin_reports, 'read_json', guard)
    monkeypatch.setattr(admin_jobs, 'read_json', guard)
    current = AdminProject(project.root)
    jobs = JobManager(current, state)
    try:
        assert current.publications == {'old': 'now'}
        assert 'unused' not in current.entries['Q1']
        assert current.detail('object:Q3')['details'] == failed
        assert current.detail('object:Q1')['details'] == diagnosis
        old = current.details.file
        assert old and not old.closed
        write(report, {'rivers': [{'river_id': 'Q1', 'status': 'ok'}]})
        assert 'details' not in current.detail('object:Q1')
        assert old.closed and current.details.file is None
        assert current.publications == {}
    finally:
        jobs.close()


@pytest.mark.parametrize('bad', [{}, {'rivers': {}}, {'rivers': [3]}, {'rivers': None}])
def test_streaming_manifest_still_rejects_invalid_structure(project, bad):
    write(project.site / 'manifest.json', bad)
    with pytest.raises(ValueError):
        project.reload()


def test_record_page_counts_and_bounds_include_off_page_rows(http, monkeypatch):
    server, call = http
    monkeypatch.setattr(server.project, 'filtered', lambda *_: pytest.fail('materialized all rows'))
    code, _, body = call('/api/records?status=all&limit=1&offset=1')
    page = json.loads(body)
    assert code == 200 and page['total'] == 4 and page['unmapped'] == 1
    assert page['bbox'] == [9, 49, 13, 53]
    assert [row['identity'] for row in page['rows']] == ['W2']
    assert call('/api/map?status=all')[0] == 200


def test_quickstatements_counts_collection_and_retention(http):
    server, call = http
    manager = server.jobs
    first, second, empty = ('a' * 32, 'b' * 32, 'c' * 32)
    line = 'Q1|P403|Q2'
    create = 'CREATE\nLAST|Lde|"Bach"\nLAST|P402|"123"\nQ1|P201|LAST'
    with manager.condition:
        for index, (ident, content) in enumerate([
                (first, f'{line}\n\n{create}\n'), (second, f'{line}\nQ3|P403|Q4\n{create}'),
                (empty, ' \n')]):
            folder = manager.directory / ident
            folder.mkdir()
            (folder / 'statements.qs').write_text(content)
            manager.jobs[ident] = dict(id=ident, action='tributaries', identity=f'Q{index + 1}',
                                       created='2000-01-01T00:00:00+00:00', status='completed', options={})
    counts = {j['id']: j['qs_count'] for j in json.loads(call('/api/jobs')[2])}
    assert counts == {first: 5, second: 6, empty: 0}

    def collect(ident, selected=True):
        return call('/api/quickstatements', dict(id=ident, selected=selected),
                    {'Content-Type': 'application/json', 'X-CSRF-Token': server.token})[0]

    assert call('/api/quickstatements', dict(id=first, selected=True))[0] == 403
    assert collect(empty) == 400
    assert collect(first) == collect(first) == collect(second) == 200
    manager.cleanup(force=True)
    assert set(manager.jobs) == {first, second}
    assert all(j.get('qs_added') for j in json.loads((manager.directory / 'jobs.json').read_text())['jobs'])
    assert json.loads(call('/api/quickstatements')[2]) == dict(count=6, text=f'{line}\n{create}\nQ3|P403|Q4\n')
    (manager.directory / second / 'statements.qs').write_text(create.replace('Bach', 'Fluss'))
    assert call('/api/quickstatements')[0] == 400
    assert collect(second, False) == 200
    assert json.loads(call('/api/quickstatements')[2])['count'] == 5
    assert collect(first, False) == 200
    assert json.loads(call('/api/quickstatements')[2]) == dict(count=0, text='')


def test_deferrals_manage_notes_review_and_release(http):
    import fcntl
    server, call = http
    root = server.project.root
    state = root.with_name(root.name + '-review-state.json')
    headers = {'Content-Type': 'application/json', 'X-CSRF-Token': server.token}
    url = '/api/deferrals'

    def page():
        status, _, data = call(url)
        assert status == 200
        return json.loads(data)

    original = page()
    assert {r['id'] for r in original['rows']} == {'Q258109', 'Q91891598'}
    assert call(url + '?id=W2')[0] == 400  # waterbody only
    assert call(url + '?id=Q3')[0] == 200
    body = dict(action='save', id='Q3', category='other', reason='Kartierung prüfen',
                note='private Notiz', revision=original['revision'])
    assert call(url, body)[0] == 403
    with open(str(state) + '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert call(url, body, headers)[0] == 409
    assert call(url, body, headers)[0] == 200
    assert call(url, body, headers)[0] == 409
    stored = json.loads(state.read_text())
    assert stored['decisions']['Q3'] == dict(category='other', reason='Kartierung prüfen')
    assert stored['annotations']['Q3']['note'] == 'private Notiz'
    old, new = 'a' * 64, 'b' * 64
    stored['rivers']['Q3'] = dict(data_fingerprint=old)
    write(state, stored)
    write(root / 'build-report.json', dict(rivers=[dict(river_id='Q3', status='review_required',
          review=dict(reviewed_data_fingerprint=old, current_data_fingerprint=new))]))
    def item():
        return next(r for r in page()['rows'] if r['id'] == 'Q3')
    assert item()['status'] == 'review_required'
    body.update(revision=page()['revision'], note='zweite Notiz')
    assert call(url, body, headers)[0] == 200
    assert item()['current'] == new and item()['note'] == 'zweite Notiz'
    body.update(action='accept', current=new, revision=page()['revision'])
    assert call(url, body, headers)[0] == 200
    assert item()['status'] == 'deferred'
    assert json.loads(state.read_text())['rivers']['Q3']['data_fingerprint'] == new
    for ident in ('Q3', 'Q258109', 'Q91891598'):
        assert call(url, dict(action='remove', id=ident, revision=page()['revision']), headers)[0] == 200
    assert not page()['rows']
    assert json.loads(state.read_text()) == dict(schema_version=1, rivers={}, decisions={}, annotations={})


def test_grouped_qa_search_actions_and_restore(project, tmp_path):
    path = tmp_path / 'qa-done.json'
    project.set_qa_state(path)
    report = project.root / 'build-report.json'
    code = 'named_waterway_without_wikidata'
    finding = dict(code=code, message='Wikidata prüfen', object_type='way', osm_id=42)

    def build(ids):
        write(report, {'rivers': [dict(river_id=key, name=name, status='published',
                                       qa={'findings': [finding]}) for key, name in ids]})

    build([('Q1', 'Bach'), ('Q3', 'Graben')])
    original = report.read_bytes()
    page = project.qa_page({})
    assert page['total'] == page['codes'][code] == 1
    assert project.qa_page({'offset': 1})['rows'] == []
    row = project.qa_page({'q': 'Graben'})['rows'][0]
    assert [r['entry_id'] for r in row['rivers']] == ['Q1', 'Q3']
    assert row['identity'] == 'Q3'
    for key in ('Q1', 'Q3'):
        assert project.qa_page({'entry_id': key})['codes'] == {code: 1}
        assert project.detail('object:' + key)['qa_counts'] == {'warning': 1}
    project.qa_change('hide', page['revision'], row['id'])
    assert project.qa_page({})['total'] == 0
    for key in ('Q1', 'Q3'):
        assert not project.detail('object:' + key)['qa_counts']
    hidden = project.qa_page({'view': 'hidden'})
    assert hidden['total'] == hidden['codes'][code] == 1
    key = hidden['rows'][0]['id']
    project.qa_change('note', page['revision'], key, 'geprüft')
    assert report.read_bytes() == original
    build([('Q3', 'Graben'), ('Q4', 'Fluss')])
    hidden = project.qa_page({'view': 'hidden', 'entry_id': 'Q4'})
    assert hidden['rows'][0]['note'] == 'geprüft'
    assert len(hidden['rows'][0]['rivers']) == 2
    project.qa_change('unhide', hidden['revision'], key)
    assert project.qa_page({})['codes'] == {code: 1}
    scope = project.qa_page({'entry_id': 'Q4'})
    project.qa_change('done', scope['revision'], scope['rows'][0]['id'])
    project.stamp = None
    assert project.qa_page({})['total'] == 0
    for key in ('Q3', 'Q4'):
        assert not project.detail('object:' + key)['qa_counts']


def test_qa_group_requires_same_osm_reference_and_evidence(project):
    finding = dict(code='check', message='Prüfen', object_type='way', osm_id=42)
    variants = [finding, dict(finding, details={'way_ids': [1]}), dict(finding, message='Anders'),
                dict(finding, severity='error'), dict(finding, object_type='relation'),
                dict(finding, osm_id=43), dict(finding, osm_id=None)]
    write(project.root / 'build-report.json', {'rivers': [
        dict(river_id=key, qa={'findings': variants + [finding]}) for key in ('Q1', 'Q3')]})
    page = project.qa_page({})
    assert page['total'] == 9
    assert sum('rivers' in r for r in page['rows']) == 7
    assert project.qa_page({'entry_id': 'Q3'})['total'] == 8


def test_qa_legacy_marks_stay_scoped_to_original_river(project, tmp_path):
    from flussdiagramme.admin_qa import _fingerprint

    state = tmp_path / 'qa-done.json'
    finding = dict(code='check', message='Prüfen', object_type='way', osm_id=42)
    write(project.root / 'build-report.json', {'rivers': [
        dict(river_id=key, qa={'findings': [finding]}) for key in ('Q1', 'Q3', 'Q4')]})
    original = dict(finding, source='model', severity='warning', details=None, identity='Q1', name='Testfluss')
    key = _fingerprint(original) + ':0'
    write(tmp_path / 'qa-hidden.json', {key: {'row': original, 'note': 'Altbestand'}})
    write(state, {'revision': project.qa_page({})['revision'], 'done': [2]})
    project.set_qa_state(state)
    page = project.qa_page({})
    assert page['total'] == page['codes']['check'] == 1
    assert page['rows'][0]['identity'] == 'Q4'
    assert project.qa_page({'view': 'hidden'})['rows'][0]['note'] == 'Altbestand'
    project.qa_change('unhide', page['revision'], key)
    page = project.qa_page({})
    assert page['total'] == 1
    assert [r['identity'] for r in page['rows'][0]['rivers']] == ['Q1', 'Q4']


def test_qa_single_hide_does_not_silence_new_rivers(project, tmp_path):
    project.set_qa_state(tmp_path / 'qa-done.json')
    finding = dict(code='check', message='Prüfen', object_type='way', osm_id=42)
    report = project.root / 'build-report.json'
    rivers = [dict(river_id=key, qa={'findings': [finding]}) for key in ('Q1', 'Q3', 'Q4')]
    write(report, {'rivers': rivers[:1]})
    page = project.qa_page({})
    project.qa_change('hide', page['revision'], page['rows'][0]['id'])
    single = project.qa_page({'view': 'hidden'})['rows'][0]['id']
    write(report, {'rivers': rivers})
    page = project.qa_page({})
    assert [r['identity'] for r in page['rows'][0]['rivers']] == ['Q3', 'Q4']
    project.qa_change('hide', page['revision'], page['rows'][0]['id'])
    project.stamp = None
    assert project.qa_page({'view': 'hidden'})['total'] == 2
    project.qa_change('unhide', page['revision'], single)
    assert project.qa_page({})['total'] == 0
    hidden = project.qa_page({'view': 'hidden'})
    assert hidden['total'] == 1 and len(hidden['rows'][0]['rivers']) == 3
    project.qa_change('unhide', page['revision'], hidden['rows'][0]['id'])
    assert project.qa_page({})['total'] == 1
