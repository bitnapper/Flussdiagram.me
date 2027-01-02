"""SVG-only publication, input conflicts, atomic commit and restart receipts."""
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import uuid
from xml.etree import ElementTree

import pytest

from flussdiagramme import admin_svg_publish as p
from flussdiagramme.admin_jobs import JobManager
from flussdiagramme.admin_rebuild import build_lock
from test_admin_console import project
from test_admin_svg import saved_waterbody, saved_geometry


OLD = b'<svg xmlns="http://www.w3.org/2000/svg" data-embedded="true" data-waterway-link-mode="host"><title>Old</title></svg>'
NEW = b'<svg xmlns="http://www.w3.org/2000/svg" data-embedded="true" data-waterway-link-mode="host"><title>Reviewed</title></svg>'


@pytest.fixture(params=['river', 'waterbody'])
def reviewed(project, tmp_path, request):
    ident = 'Q1'
    if request.param == 'waterbody':
        directory = project.site / 'waterbodies/Q1'; directory.mkdir()
        (directory / 'waterbody.json').write_text(json.dumps(saved_waterbody()))
        (directory / 'Q1.geojson').write_text(json.dumps(saved_geometry()))
        (directory / 'Q1.svg').write_bytes(OLD)
        manifest = project.site / 'manifest.json'; data = json.loads(manifest.read_text())
        data['rivers'].append(dict(river_id='Q1', entity_kind='waterbody', name='Testsee', artifacts={
            'river_json':'waterbodies/Q1/waterbody.json', 'svg':'waterbodies/Q1/Q1.svg', 'geojson':'waterbodies/Q1/Q1.geojson'}))
        manifest.write_text(json.dumps(data)); project.reload()
        ident = 'waterbody:Q1'
    project.artifact(ident, 'svg').write_bytes(OLD)
    directory = tmp_path / uuid.uuid4().hex; directory.mkdir()
    shutil.copyfile(project.artifact(ident, 'river_json'), directory / 'model.json')
    if request.param == 'waterbody':
        shutil.copyfile(project.artifact(ident, 'geojson'), directory / 'geometry.geojson')
    p.prepare(project, ident, directory)
    (directory / 'preview.svg').write_bytes(NEW)
    p.finish(project, ident, directory)
    return project, ident, directory


def files(root):
    return {str(path):hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob('*') if path.is_file() and not path.name.endswith('.lock')}


def destination(tmp_path):
    result = tmp_path / uuid.uuid4().hex; result.mkdir(); return result


def test_only_exact_svg_changes_with_backup_and_receipt(reviewed, tmp_path):
    project, ident, source = reviewed; before = files(project.root)
    target = project.artifact(ident, 'svg'); target.chmod(0o640)
    job = destination(tmp_path)
    p.publish(project.root, source, job, ident)
    assert target.read_bytes() == NEW
    assert target.stat().st_mode & 0o777 == 0o640
    assert (job / 'previous.svg').read_bytes() == OLD
    before[str(target)] = hashlib.sha256(NEW).hexdigest()
    assert files(project.root) == before
    assert p.applied(project.root, source, job, ident)
    with pytest.raises(ValueError, match='seit der Vorschau geändert'):
        p.publish(project.root, source, destination(tmp_path), ident)


@pytest.mark.parametrize('change', ['river_json', 'svg', 'manifest', 'preview'])
def test_modified_inputs_or_result_require_new_preview(reviewed, tmp_path, change):
    project, ident, source = reviewed
    path = (source / 'preview.svg' if change == 'preview' else project.site / 'manifest.json'
            if change == 'manifest' else project.artifact(ident, change))
    with path.open('ab') as stream: stream.write(b' ')
    target = project.artifact(ident, 'svg'); before = target.read_bytes()
    with pytest.raises(ValueError): p.publish(project.root, source, destination(tmp_path), ident)
    assert target.read_bytes() == before


def test_waterbody_geometry_change_blocks_publication(reviewed, tmp_path):
    project, ident, source = reviewed
    if not ident.startswith('waterbody:'):
        return
    with project.artifact(ident, 'geojson').open('ab') as stream: stream.write(b' ')
    with pytest.raises(ValueError): p.publish(project.root, source, destination(tmp_path), ident)
    assert project.artifact(ident, 'svg').read_bytes() == OLD


def test_identity_cannot_be_switched(reviewed, tmp_path):
    project, ident, source = reviewed
    other = 'Q1' if ident.startswith('waterbody:') else 'waterbody:Q1'
    with pytest.raises(ValueError, match='gehört nicht'):
        p.publish(project.root, source, destination(tmp_path), other)


def test_native_lock_blocks_svg_replacement(reviewed, tmp_path):
    project, ident, source = reviewed
    with build_lock(project.root, exclusive=True):
        with pytest.raises(ValueError, match='gerade verwendet'):
            p.publish(project.root, source, destination(tmp_path), ident)
    assert project.artifact(ident, 'svg').read_bytes() == OLD


def test_identical_preview_records_success_without_replacing_target(reviewed, tmp_path):
    project, ident, source = reviewed
    job = destination(tmp_path)
    target = project.artifact(ident, 'svg')
    (source / 'preview.svg').write_bytes(OLD)
    p.finish(project, ident, source)
    before = target.stat()
    p.publish(project.root, source, job, ident)
    assert os.path.samestat(before, target.stat()) and target.stat().st_mtime_ns == before.st_mtime_ns
    assert not (job / 'previous.svg').exists()
    receipt = json.loads((job / 'svg-published.json').read_text())
    assert receipt['phase'] == 'unchanged'
    assert p.applied(project.root, source, job, ident) == receipt['published']


def test_identical_preview_needs_successfully_saved_receipt(reviewed, tmp_path, monkeypatch):
    project, ident, source = reviewed
    job = destination(tmp_path)
    (source / 'preview.svg').write_bytes(OLD)
    p.finish(project, ident, source)

    def full(fd):
        raise OSError(errno.ENOSPC, 'No space left on device')

    monkeypatch.setattr(os, 'fsync', full)
    with pytest.raises(OSError, match='No space'):
        p.publish(project.root, source, job, ident)
    assert not list(job.iterdir())
    assert p.applied(project.root, source, job, ident) is None


def test_legacy_prepared_receipt_cannot_prove_identical_svg_was_published(reviewed, tmp_path):
    project, ident, source = reviewed
    job = destination(tmp_path)
    (source / 'preview.svg').write_bytes(OLD)
    p.finish(project, ident, source)
    review, _ = p.proof(project.root, source, ident)
    receipt = dict(review, phase='prepared', preview_job=source.name, published='2027-01-02T00:00:00Z')
    p.write_json(job / 'svg-published.json', receipt)
    assert p.applied(project.root, source, job, ident) is None
    assert json.loads((job / 'svg-published.json').read_text()) == receipt


def test_full_disk_during_backup_leaves_no_partial_file_or_receipt(reviewed, tmp_path, monkeypatch):
    project, ident, source = reviewed
    job = destination(tmp_path)

    def full(fd):
        raise OSError(errno.ENOSPC, 'No space left on device')

    with monkeypatch.context() as patch:
        patch.setattr(os, 'fsync', full)
        with pytest.raises(OSError, match='No space'):
            p.publish(project.root, source, job, ident)
    assert not list(job.iterdir())
    assert project.artifact(ident, 'svg').read_bytes() == OLD
    assert p.applied(project.root, source, job, ident) is None
    p.publish(project.root, source, job, ident)
    assert (job / 'previous.svg').read_bytes() == OLD


def test_existing_backup_is_never_overwritten(reviewed, tmp_path):
    project, ident, source = reviewed
    job = destination(tmp_path)
    (job / 'previous.svg').write_bytes(b'keep')
    with pytest.raises(FileExistsError):
        p.publish(project.root, source, job, ident)
    assert (job / 'previous.svg').read_bytes() == b'keep'
    assert not (job / 'svg-published.json').exists()
    assert project.artifact(ident, 'svg').read_bytes() == OLD


def test_stop_after_atomic_replace_is_recognized(reviewed, tmp_path, monkeypatch):
    project, ident, source = reviewed; job = destination(tmp_path)
    write = p.write_json
    def fail_receipt(path, value):
        if value.get('phase') == 'applied': raise OSError('simulated crash after rename')
        write(path, value)
    with monkeypatch.context() as patch:
        patch.setattr(p, 'write_json', fail_receipt)
        with pytest.raises(OSError): p.publish(project.root, source, job, ident)
    assert project.artifact(ident, 'svg').read_bytes() == NEW
    assert p.applied(project.root, source, job, ident)
    assert json.loads((job / 'svg-published.json').read_text())['phase'] == 'applied'


def test_stop_before_replace_does_not_commit_on_recovery(reviewed, tmp_path, monkeypatch):
    project, ident, source = reviewed; job = destination(tmp_path)
    def stop(*args): raise OSError('simulated crash before rename')
    monkeypatch.setattr(p, '_replace', stop)
    with pytest.raises(OSError): p.publish(project.root, source, job, ident)
    assert project.artifact(ident, 'svg').read_bytes() == OLD
    assert p.applied(project.root, source, job, ident) is None


def test_embedding_mode_cannot_be_changed_by_adoption(reviewed, tmp_path):
    project, ident, source = reviewed
    (source / 'preview.svg').write_bytes(NEW.replace(b'embedded="true"', b'embedded="false"'))
    p.finish(project, ident, source)
    with pytest.raises(ValueError, match='Einbettungs- oder Linkmodus'):
        p.publish(project.root, source, destination(tmp_path), ident)


def wait(manager, job):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and manager.jobs[job['id']]['status'] in {'queued', 'running'}:
        time.sleep(.02)
    result = manager.jobs[job['id']]
    log = manager.directory / job['id'] / 'output.log'
    assert result['status'] == 'completed', (result['error'], log.read_text() if log.exists() else '')


def test_shared_svg_target_is_not_offered_for_adoption(reviewed, tmp_path):
    project, ident, source = reviewed
    manifest = project.site / 'manifest.json'; data = json.loads(manifest.read_text())
    data['rivers'].append(dict(river_id='R999', name='Other', artifacts=dict(
        svg=project.entries[ident]['artifacts']['svg'])))
    manifest.write_text(json.dumps(data)); project.reload()
    directory = destination(tmp_path)
    assert p.prepare(project, ident, directory) == {}
    assert not (directory / 'svg-source.json').exists()


@pytest.mark.skipif(not os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND'), reason='real native worker required')
@pytest.mark.parametrize('embedded', [True, False])
def test_real_preview_adoption_and_history_recovery(reviewed, embedded):
    from flussdiagramme.model import RiverModel
    project, ident, _ = reviewed
    old = OLD if embedded else OLD.replace(b'embedded="true"', b'embedded="false"')
    project.artifact(ident, 'svg').write_bytes(old)
    # Radial diagrams have their own link structure, not the river link-mode attribute.
    if ident.startswith('waterbody:'):
        project.artifact(ident, 'svg').write_bytes(old.replace(b' data-waterway-link-mode="host"', b''))
    else:
        model = RiverModel(wikidata_id='Q1', name='Testfluss', mouth_node_id=1,
                           source_node_id=2, main_length_km=1, main_path=[1, 2])
        project.artifact(ident, 'river_json').write_text(json.dumps(model.as_dict()))
    manager = JobManager(project, rust_command=Path(os.environ['FLUSSDIAGRAMME_TEST_RUST_COMMAND']))
    try:
        preview = manager.submit('svg', ident); wait(manager, preview)
        assert manager.listing()[0]['can_publish_svg']
        output = manager.file(preview['id'], 'preview.svg').read_bytes()
        attrs = ElementTree.fromstring(output).attrib
        assert attrs['data-embedded'] == str(embedded).lower()
        before = files(project.root)
        job = manager.submit('publish_svg', ident, {'source_job':preview['id']}); wait(manager, job)
        target = project.artifact(ident, 'svg')
        before[str(target)] = hashlib.sha256(output).hexdigest()
        assert files(project.root) == before
        assert manager.jobs[preview['id']]['published']
        assert not next(j for j in manager.listing() if j['id'] == preview['id'])['can_publish_svg']
    finally:
        manager.close()
    path = manager.directory / 'jobs.json'; state = json.loads(path.read_text())
    for record in state['jobs']:
        if record['id'] == preview['id']: record.pop('published')
        if record['id'] == job['id']: record['status'] = 'running'
    path.write_text(json.dumps(state))
    restored = JobManager(project, manager.directory)
    try:
        assert restored.jobs[job['id']]['status'] == 'completed'
        assert restored.jobs[preview['id']]['published']
    finally:
        restored.close()
