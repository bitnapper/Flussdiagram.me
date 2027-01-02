"""Damaged QA decisions must not prevent startup or be overwritten."""
import json

import pytest

from flussdiagramme.admin_jobs import JobManager
from flussdiagramme.admin_reports import AdminProject
from test_admin_console import http, manager, project, write


def findings(project):
    write(project.root / 'build-report.json', {'rivers': [
        dict(river_id='Q1', status='published', qa={'findings': [
            dict(code='check', message='Prüfen'), dict(code='other', message='Zweiter Befund')]})]})
    return project.qa_page({})


@pytest.mark.parametrize('kind,raw', [
    ('done', b'{}'), ('done', b'{"revision":'), ('done', b'[]'),
    ('done', b'{"revision":"REV","done":[1,true]}'),
    ('done', b'{"revision":"REV","done":[1],"done":[]}'),
    ('done', b'{"revision":"REV","done":[1,9223372036854775808]}'),
    ('hidden', b'[]'), ('hidden', b'{"group-abc":{}}'), ('hidden', b'\xff'),
    ('hidden', b'{"bad":{"row":{},"note":""}}'),
])
def test_bad_file_blocks_only_its_own_actions(project, tmp_path, kind, raw):
    page = findings(project)
    directory = tmp_path / 'jobs'
    directory.mkdir()
    path = directory / f'qa-{kind}.json'
    raw = raw.replace(b'REV', page['revision'].encode())
    path.write_bytes(raw)
    jobs = JobManager(project, directory)
    jobs.close()
    page = project.qa_page({})
    assert page['total'] == 2
    assert path.name in page['state_errors'][kind]
    ident = page['rows'][0]['id']
    for action in (['done'] if kind == 'done' else ['hide', 'unhide', 'note']):
        with pytest.raises(ValueError, match=path.name):
            project.qa_change(action, page['revision'], ident)
    assert project.qa_change('hide' if kind == 'done' else 'done', page['revision'], ident)
    assert path.read_bytes() == raw
    assert project.qa_page({})['total'] == 1
    write(path, {} if kind == 'hidden' else dict(revision=page['revision'], done=[]))
    restarted = AdminProject(project.root)
    restarted.set_qa_state(directory / 'qa-done.json')
    restored = restarted.qa_page({})
    assert not restored['state_errors'] and restored['total'] == 1
    assert restarted.qa_change('hide' if kind == 'hidden' else 'done', restored['revision'], restored['rows'][0]['id'])


@pytest.mark.parametrize('defect', ['message', 'note', 'fingerprint'])
def test_invalid_hidden_snapshot_does_not_apply_partial_decisions(project, tmp_path, defect):
    page = findings(project)
    project.set_qa_state(tmp_path / 'qa-done.json')
    for row in page['rows']:
        project.qa_change('hide', page['revision'], row['id'])
    path = tmp_path / 'qa-hidden.json'
    data = json.loads(path.read_text())
    last = list(data.values())[-1]
    if defect == 'message':
        del last['row']['message']
    elif defect == 'note':
        last['note'] = '\ud800'
    else:
        last['row']['message'] = 'Geändert'
    path.write_text(json.dumps(data))
    restarted = AdminProject(project.root)
    restarted.set_qa_state(tmp_path / 'qa-done.json')
    assert restarted.qa_page({})['total'] == 2
    assert restarted.qa_page({'view': 'hidden'})['total'] == 0
    assert restarted.detail('object:Q1')['qa_counts'] == {'warning': 2}


def test_damaged_files_on_reload_keep_http_available(http):
    server, call = http
    jobs = server.jobs
    for name in ('qa-hidden.json', 'qa-done.json'):
        (jobs.directory / name).write_bytes(b'{')
    findings(server.project)
    status, _, body = call('/api/summary')
    assert status == 200
    warnings = ' '.join(json.loads(body)['warnings'])
    assert 'qa-hidden.json' in warnings and 'qa-done.json' in warnings
    page = json.loads(call('/api/qa')[2])
    headers = {'Content-Type': 'application/json', 'X-CSRF-Token': server.token}
    for action in ('done', 'hide', 'unhide', 'note'):
        body = dict(revision=page['revision'], id=page['rows'][0]['id'])
        if action == 'note':
            body['note'] = 'Test'
        status, _, response = call('/api/qa/' + action, body, headers)
        assert status == 400 and 'qa-' in json.loads(response)['error']
    assert call('/api/jobs')[0] == 200


def test_external_corruption_after_loading_is_not_overwritten(project, tmp_path):
    page = findings(project)
    path = tmp_path / 'qa-done.json'
    project.set_qa_state(path)
    path.write_bytes(b'{')
    with pytest.raises(ValueError, match='qa-done.json'):
        project.qa_change('done', page['revision'], page['rows'][0]['id'])
    assert path.read_bytes() == b'{'
    assert 'done' in project.qa_page({})['state_errors']
