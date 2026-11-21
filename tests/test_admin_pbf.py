"""Exercise the real job queue with a local script, never downloading PBF data."""
import fcntl
import hashlib
from pathlib import Path

import pytest

from riverfahrplan.admin_config import ConfigEditor
from riverfahrplan.admin_jobs import JobManager, pbf_update_lock
from test_admin_console import project, wait_for


@pytest.fixture
def updates(project, tmp_path):
    root = tmp_path / 'checkout'; root.mkdir()
    (root / 'scripts').mkdir()
    (root / 'scripts/project-config.sh').write_text('# fixture\n')
    (root / 'update-pbf.sh').write_text('''#!/bin/sh
set -eu
. "$RIVERFAHRPLAN_CONFIG"
printf '%s\\n' "$@"
printf 'config=%s\\n' "$RIVERFAHRPLAN_CONFIG"
''')
    path = root / 'build.local.conf'
    path.write_text("PBF_REGIONS='europe/dach europe/france'\n")
    manager = JobManager(project, config=ConfigEditor(path, project.root), project_root=root)
    yield manager
    manager.close()


def digest(root):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}


def test_update_uses_existing_script_explicit_regions_and_private_empty_config(updates):
    before = digest(updates.project.root)
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')
    assert job['regions'] == ['europe/dach', 'europe/france']
    log = updates.file(job['id'], 'output.log').read_text()
    assert log.startswith('--download\neurope/dach\neurope/france\n')
    config = updates.directory / job['id'] / 'pbf-update.conf'
    assert config.stat().st_mode & 0o777 == 0o600
    assert 'PBF_REGIONS' not in config.read_text()
    assert updates.listing()[0]['files'] == []
    with pytest.raises(ValueError): updates.file(job['id'], 'pbf-update.conf')
    assert digest(updates.project.root) == before


def test_queued_selection_survives_configuration_change(updates):
    # Block the worker until both submissions and the config edit have completed.
    with updates.condition:
        first = updates.submit('pbf_update')
        updates.config.path.write_text("PBF_REGIONS='europe/germany'\n")
        second = updates.submit('pbf_update')
    wait_for(lambda: all(updates.jobs[j['id']]['status'] == 'completed' for j in (first, second)))
    assert 'europe/dach\neurope/france' in updates.file(first['id'], 'output.log').read_text()
    assert 'europe/germany' in updates.file(second['id'], 'output.log').read_text()


@pytest.mark.parametrize('content', ["", "PBF_REGIONS='../dach'", "PBF_REGIONS='europe/dach;touch /tmp/no'", "PBF_REGIONS='europe/dach europe/dach'", "PBF_REGIONS=$(printf europe/dach)"])
def test_invalid_or_dynamic_region_selection_rejected(updates, content):
    updates.config.path.write_text(content)
    with pytest.raises(ValueError): updates.submit('pbf_update')
    assert updates.listing() == []


def test_unrelated_shell_quoted_values_not_executed(updates, tmp_path):
    marker = tmp_path / 'marker'
    updates.config.path.write_text(f"PBF_REGIONS='europe/dach'\nOTHER='$(touch {marker})'\n")
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')
    assert not marker.exists()


def test_options_and_object_identity_not_accepted(updates):
    for ident, options in [('Q1', {}), (None, {'regions': ['europe/france']}), (None, {'full': True})]:
        with pytest.raises(ValueError): updates.submit('pbf_update', ident, options)


def test_unavailable_checkout_rejected(project):
    manager = JobManager(project)
    try:
        assert not manager.pbf_update_enabled
        with pytest.raises(ValueError): manager.submit('pbf_update')
    finally: manager.close()


def test_update_failure_keeps_log_and_returncode(updates):
    (updates.project_root / 'update-pbf.sh').write_text('echo "fixture failure" >&2; exit 7\n')
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'failed')
    assert updates.jobs[job['id']]['returncode'] == 7
    assert 'fixture failure' in updates.file(job['id'], 'output.log').read_text()


def test_cancel_update_process_group(updates):
    (updates.project_root / 'update-pbf.sh').write_text('echo started; sleep 30\n')
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.process is not None)
    updates.cancel(job['id'])
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'cancelled')


def test_update_lock_excludes_other_console(updates):
    with pbf_update_lock(updates.project_root):
        with pytest.raises(ValueError, match='anderen Konsole'):
            with pbf_update_lock(updates.project_root): pass


def test_update_respects_native_build_lock(updates):
    path = updates.project.root / '.native-build.lock'
    with path.open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        job = updates.submit('pbf_update')
        wait_for(lambda: updates.jobs[job['id']]['status'] == 'failed')
        assert 'Build wird gerade' in updates.jobs[job['id']]['error']
