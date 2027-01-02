"""Reject damaged job histories before processing any individual job."""
import json

import pytest

from flussdiagramme.admin_jobs import JobManager
from test_admin_console import project, write


def history(project, jobs):
    return dict(schema_version=1, build=str(project.root), jobs=jobs)


def reject(project, path, reason):
    before = path.read_bytes()
    with pytest.raises(ValueError, match=reason) as error:
        manager = JobManager(project, path.parent)
        manager.close()
    assert str(path) in str(error.value)
    assert path.read_bytes() == before


@pytest.mark.parametrize('content,reason', [
    (b'[]', 'Objekt'), (b'{', 'JSON'), (b'\xff', 'UTF-8'),
    (b'{"schema_version":true}', 'schema_version'),
    (b'{"jobs":[],"jobs":[]}', 'Doppelter'),
])
def test_unreadable_history(project, tmp_path, content, reason):
    path = tmp_path / 'jobs.json'
    path.write_bytes(content)
    reject(project, path, reason)


@pytest.mark.parametrize('fields,reason', [
    ({'id': '../job'}, 'Kennung'),
    ({'status': None}, 'status'), ({'status': ['running']}, 'status'),
    ({'action': 'unknown'}, 'action'), ({'action': {}}, 'action'),
    ({'identity': []}, 'identity'), ({'options': []}, 'options'),
    ({'created': 123}, 'created'), ({'regions': 'dach'}, 'regions'),
    ({'returncode': True}, 'returncode'), ({'qs_added': []}, 'qs_added'),
    ({'action': 'build', 'options': {'mode': []}}, 'options.mode'),
    ({'action': 'upload', 'options': {}}, 'options.dry_run'),
    ({'error': '\ud800'}, 'UTF-8'),
    ({'action': 'publish_svg', 'identity': 'Q1', 'options': {}}, 'source_job'),
    ({'action': 'publish', 'identity': 'Q1', 'options': {'source_job': []}}, 'source_job'),
])
def test_invalid_job_is_identified(project, tmp_path, fields, reason):
    path = tmp_path / 'jobs.json'
    job = dict(id='a' * 32, action='gkz', status='failed', options={})
    job.update(fields)
    path.write_text(json.dumps(history(project, [job])))
    reject(project, path, 'Auftrag 1.*' + reason)


@pytest.mark.parametrize('invalid,reason', [
    ({'id': 'a' * 32, 'action': 'upload', 'status': 'failed', 'options': {'dry_run': False}}, 'Doppelte'),
    ({'id': 'b' * 32, 'action': 'gkz'}, 'status'),
    ({'id': 'b' * 32, 'status': 'completed'}, 'action'),
    (None, 'Objekt'),
])
def test_entire_history_checked_before_reports_or_cleanup(project, tmp_path, invalid, reason):
    path = tmp_path / 'jobs.json'
    first = dict(id='a' * 32, action='svg', status='completed', identity='Q1',
                 created='2000-01-01T00:00:00+00:00', options={})
    report = tmp_path / first['id'] / 'review.json'
    write(report, {})
    write(path, history(project, [first, invalid]))
    reject(project, path, 'Auftrag 2.*' + reason)
    assert report.is_file() and report not in project.report_paths
    # A corrected file can immediately acquire the same directory lock.
    write(path, history(project, [dict(first, status='running')]))
    manager = JobManager(project, tmp_path)
    try:
        assert manager.jobs[first['id']]['status'] == 'interrupted'
    finally:
        manager.close()


def test_mismatched_build_names_both_paths(project, tmp_path):
    path = tmp_path / 'jobs.json'
    write(path, dict(history(project, []), build='/previous/dist'))
    reject(project, path, '/previous/dist')
    with pytest.raises(ValueError, match=str(project.root)):
        JobManager(project, tmp_path)


def test_dangling_state_symlink_is_preserved(project, tmp_path):
    path = tmp_path / 'jobs.json'
    path.symlink_to(tmp_path / 'missing')
    with pytest.raises(ValueError, match='jobs.json.*reguläre Datei'):
        manager = JobManager(project, tmp_path)
        manager.close()
    assert path.is_symlink()


def test_publication_reference_checked_even_if_preview_is_listed_last(project, tmp_path):
    path = tmp_path / 'jobs.json'
    source = dict(id='b' * 32, action='svg', identity='Q1', status='completed')
    job = dict(id='a' * 32, action='publish_svg', identity='Q2', status='failed',
               options={'source_job': source['id']})
    write(path, history(project, [job, source]))
    reject(project, path, 'Auftrag 1.*source_job')


def test_expired_preview_does_not_block_history(project, tmp_path):
    job = dict(id='2026-12-22T15:30:20.417880Z', action='publish_svg', identity='waterbody:Q1',
               status='completed', options={'source_job': 'b' * 32})
    (tmp_path / job['id']).mkdir()
    write(tmp_path / 'jobs.json', history(project, [job]))
    manager = JobManager(project, tmp_path)
    try:
        assert manager.jobs[job['id']]['status'] == 'completed'
    finally:
        manager.close()
