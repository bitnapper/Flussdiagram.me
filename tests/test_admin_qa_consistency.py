"""QA decisions must agree with the map and survive a restart after failures."""
import errno
import json
from pathlib import Path
import sqlite3

import pytest

from flussdiagramme.admin_reports import AdminProject
from test_admin_console import http, manager, project, write


def grouped(project):
    finding = dict(code='check', message='Prüfen', object_type='way', osm_id=42)
    write(project.root / 'build-report.json', {'rivers': [
        dict(river_id=key, status='published', qa={'findings': [finding]}) for key in ('Q1', 'Q3')]})
    return project.qa_page({})


def snapshot(project):
    return (project.qa_page({}), project.qa_page({'view': 'hidden'}),
            [project.detail('object:' + key)['qa_counts'].copy() for key in ('Q1', 'Q3')])


@pytest.mark.parametrize('action', ['done', 'hide', 'unhide'])
@pytest.mark.parametrize('failure', ['second_row', 'commit', 'replace'])
def test_failed_group_change_can_be_retried(project, tmp_path, monkeypatch, action, failure):
    path = tmp_path / 'qa-done.json'
    project.set_qa_state(path)
    page = grouped(project)
    ident = page['rows'][0]['id']
    if action == 'unhide':
        project.qa_change('hide', page['revision'], ident)
        ident = project.qa_page({'view': 'hidden'})['rows'][0]['id']
        project.qa_change('note', page['revision'], ident, 'behalten')
    before = snapshot(project)
    records = [project.qa.objects[key] for key in ('Q1', 'Q3')]
    saved = {p: p.read_bytes() for p in tmp_path.glob('qa-*.json')}
    db = project.qa.db
    if failure == 'second_row':
        db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON findings WHEN OLD.rowid = 2
                      BEGIN SELECT RAISE(ABORT, 'index error'); END""")
    elif failure == 'commit':
        def deny_commit(op, arg, *args):
            if op == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(deny_commit)
    else:
        def full(*args):
            raise OSError(errno.ENOSPC, 'No space left on device')
        monkeypatch.setattr(Path, 'replace', full)

    with pytest.raises((OSError, sqlite3.Error)):
        project.qa_change(action, page['revision'], ident)
    monkeypatch.undo()
    if failure == 'second_row':
        db.execute('DROP TRIGGER fail')
    elif failure == 'commit':
        db.set_authorizer(None)
    assert {p: p.read_bytes() for p in tmp_path.glob('qa-*.json')} == saved
    assert not project.qa.done
    assert [r['qa_counts'] for r in records] == before[2]
    assert snapshot(project) == before
    restarted = AdminProject(project.root)
    restarted.set_qa_state(path)
    assert snapshot(restarted) == before
    assert project.qa_change(action, page['revision'], ident)
    opened, hidden, counts = snapshot(project)
    assert opened['total'] == int(action == 'unhide')
    assert hidden['total'] == int(action == 'hide')
    assert counts == ([{'warning': 1}] * 2 if action == 'unhide' else [{}, {}])


def test_qa_index_error_returns_json_and_keeps_findings(http):
    server, call = http
    page = grouped(server.project)
    server.project.qa.db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON findings WHEN OLD.rowid = 2
                                   BEGIN SELECT RAISE(ABORT, 'index error'); END""")
    headers = {'Content-Type': 'application/json', 'X-CSRF-Token': server.token}
    body = dict(revision=page['revision'], id=page['rows'][0]['id'])
    status, _, response = call('/api/qa/done', body, headers)
    assert status == 500 and 'QA' in json.loads(response)['error']
    assert json.loads(call('/api/qa')[2]) == page
