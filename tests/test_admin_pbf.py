"""Exercise the real job queue with a local script, never downloading PBF data."""
import fcntl
import hashlib
from pathlib import Path

import pytest

from flussdiagramme.admin_config import ConfigEditor
from flussdiagramme.admin_jobs import JobManager, pbf_update_lock
from test_admin_console import project, wait_for


@pytest.fixture
def updates(project, tmp_path):
    root = tmp_path / 'checkout'; root.mkdir()
    (root / 'scripts').mkdir()
    (root / 'scripts/project-config.sh').write_text('# fixture\n')
    (root / 'scripts/update-pbf.sh').write_text('''#!/bin/sh
set -eu
. "$FLUSSDIAGRAMME_CONFIG"
printf '%s\\n' "$@"
printf 'regions=%s\\n' "$PBF_REGIONS"
printf 'config=%s\\n' "$FLUSSDIAGRAMME_CONFIG"
''')
    path = root / 'build.local.conf'
    path.write_text("PBF_REGIONS='europe/dach europe/france'\n")
    manager = JobManager(project, config=ConfigEditor(path, project.root), project_root=root)
    yield manager
    manager.close()


def digest(root):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}


def test_update_uses_existing_script_and_private_config_snapshot(updates):
    before = digest(updates.project.root)
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')
    assert job['regions'] == ['europe/dach', 'europe/france']
    log = updates.file(job['id'], 'output.log').read_text()
    assert log.startswith('--download\n--require-regions\nregions=europe/dach europe/france\n')
    config = updates.directory / job['id'] / 'pbf-update.conf'
    assert config.stat().st_mode & 0o777 == 0o600
    assert config.read_bytes() == updates.config.path.read_bytes()
    assert updates.listing()[0]['files'] == []
    with pytest.raises(ValueError): updates.file(job['id'], 'pbf-update.conf')
    assert digest(updates.project.root) == before


def test_queued_selection_survives_configuration_change(updates):
    # A queued update blocks a second submission, even after changing the selection.
    with updates.condition:
        first = updates.submit('pbf_update')
        updates.config.path.write_text("PBF_REGIONS='europe/germany'\n")
        with pytest.raises(ValueError, match='PBF-Update wartet bereits'):
            updates.submit('pbf_update')
        assert len(updates.jobs) == 1
    wait_for(lambda: updates.jobs[first['id']]['status'] == 'completed')
    second = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[second['id']]['status'] == 'completed')
    assert 'europe/dach europe/france' in updates.file(first['id'], 'output.log').read_text()
    assert 'europe/germany' in updates.file(second['id'], 'output.log').read_text()


@pytest.mark.parametrize('content', ["", "PBF_REGIONS='../dach'", "PBF_REGIONS='europe/dach;touch /tmp/no'", "PBF_REGIONS='europe/dach europe/dach'"])
def test_invalid_literal_region_selection_rejected(updates, content):
    updates.config.path.write_text(content)
    with pytest.raises(ValueError): updates.submit('pbf_update')
    assert updates.listing() == []


def test_unrelated_shell_quoted_values_not_executed(updates, tmp_path):
    marker = tmp_path / 'marker'
    updates.config.path.write_text(f"PBF_REGIONS='europe/dach'\nOTHER='$(touch {marker})'\n")
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')
    assert not marker.exists()


@pytest.mark.parametrize('extra', ['BUILD_RUST_COMMAND="$PWD/rust/worker"', 'export SOMETHING="$PWD"', 'if true; then :; fi'])
def test_shell_editor_does_not_block_update(updates, extra):
    updates.config.path.write_text("PBF_REGIONS='europe/dach'\n" + extra + '\n')
    assert not updates.config.snapshot()['read_only']
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] in {'completed', 'failed'})
    assert updates.jobs[job['id']]['status'] == 'completed'
    assert 'regions=europe/dach' in updates.file(job['id'], 'output.log').read_text()


def test_dynamic_regions_are_resolved_only_when_job_runs(updates, tmp_path):
    marker = tmp_path / 'executed'
    updates.config.path.write_text(f'PBF_REGIONS=$(touch "{marker}"; printf europe/dach)\n')
    with updates.condition:
        job = updates.submit('pbf_update')
        assert not marker.exists()
        updates.config.path.write_text("PBF_REGIONS='europe/france'\n")
    wait_for(lambda: updates.jobs[job['id']]['status'] in {'completed', 'failed'})
    assert updates.jobs[job['id']]['status'] == 'completed'
    assert marker.exists()
    assert 'regions=europe/dach' in updates.file(job['id'], 'output.log').read_text()


def test_real_console_update_handles_readonly_config_and_applies_diffs(project, tmp_path, monkeypatch):
    import json
    from test_pbf_diff_updates import setup_update
    root, _, env, pbf = setup_update(tmp_path)
    config = root / 'build.local.conf'
    config.write_text("PBF_REGIONS='europe/dach'\nBUILD_RUST_COMMAND=\"$PWD/rust/worker\"\n")
    for key in ('PATH', 'DIFF_MODE', 'COMMAND_LOG', 'NOTIFICATION_LOG'):
        monkeypatch.setenv(key, env[key])
    manager = JobManager(project, project_root=root, config=ConfigEditor(config, project.root))
    try:
        assert not manager.config.snapshot()['read_only']
        job = manager.submit('pbf_update')
        wait_for(lambda: manager.jobs[job['id']]['status'] in {'completed', 'failed'})
        log = manager.file(job['id'], 'output.log').read_text()
        assert manager.jobs[job['id']]['status'] == 'completed', log
        assert 'PBF-Auswahl: europe/dach' in log
        assert json.loads(pbf.read_text())['seq'] == 2
        assert not Path(env['COMMAND_LOG'] + '.curl').exists()
    finally:
        manager.close()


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
    (updates.project_root / 'scripts/update-pbf.sh').write_text('echo "fixture failure" >&2; exit 7\n')
    job = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'failed')
    assert updates.jobs[job['id']]['returncode'] == 7
    assert 'fixture failure' in updates.file(job['id'], 'output.log').read_text()


def test_cancel_update_process_group(updates):
    (updates.project_root / 'scripts/update-pbf.sh').write_text('echo started; sleep 30\n')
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


def test_running_and_cancelling_update_block_further_submissions(updates):
    script = updates.project_root / 'scripts/update-pbf.sh'
    original = script.read_text()
    script.write_text('echo started; sleep 30\n')
    first = updates.submit('pbf_update')
    try:
        wait_for(lambda: updates.process is not None)
        with pytest.raises(ValueError, match='PBF-Update wartet bereits'):
            updates.submit('pbf_update')
        with updates.condition:
            updates.jobs[first['id']]['cancel_requested'] = True
            with pytest.raises(ValueError, match='PBF-Update wartet bereits'):
                updates.submit('pbf_update')
        assert len(updates.jobs) == 1
    finally:
        updates.cancel(first['id'])
    wait_for(lambda: updates.jobs[first['id']]['status'] == 'cancelled')
    script.write_text(original)
    second = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[second['id']]['status'] == 'completed')


def test_failed_update_allows_new_submission(updates):
    script = updates.project_root / 'scripts/update-pbf.sh'
    original = script.read_text()
    script.write_text('exit 7\n')
    first = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[first['id']]['status'] == 'failed')
    script.write_text(original)
    second = updates.submit('pbf_update')
    wait_for(lambda: updates.jobs[second['id']]['status'] == 'completed')


def test_simultaneous_submissions_accept_exactly_one_update(updates):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import shlex
    marker = updates.project_root / 'release-update'
    script = updates.project_root / 'scripts/update-pbf.sh'
    script.write_text(script.read_text() + 'while [ ! -f ' + shlex.quote(str(marker)) + ' ]; do sleep 0.05; done\n')
    barrier = Barrier(8)
    def submit():
        barrier.wait(timeout=5)
        try:
            return updates.submit('pbf_update')
        except ValueError as exc:
            return str(exc)
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: submit(), range(8)))
        assert sum(isinstance(result, dict) for result in results) == 1
        assert sum(isinstance(result, str) and 'PBF-Update wartet bereits' in result for result in results) == 7
        assert len(updates.jobs) == 1
        assert len([path for path in updates.directory.iterdir() if path.is_dir()]) == 1
    finally:
        marker.touch()
    job = next(result for result in results if isinstance(result, dict))
    wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')


def local_file(updates, region='europe/dach', host='download.geofabrik.de'):
    import osmium
    from flussdiagramme.admin_config import pbf_revision
    directory = updates.project_root / 'var/pbf'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (region.split('/')[-1] + '-latest.osm.pbf')
    header = osmium.io.Header()
    header.set('osmosis_replication_base_url', f'https://{host}/{region}/updates/')
    header.set('osmosis_replication_sequence_number', '41')
    with osmium.SimpleWriter(str(path), header=header) as writer:
        writer.add_node(osmium.osm.mutable.Node(id=1, location=(1, 1)))
    return dict(name=path.name, revision=pbf_revision(path.stat()))


def test_single_updates_queue_different_files_only(updates):
    dach = local_file(updates)
    europe = local_file(updates, 'europe')
    with updates.condition:
        first = updates.submit('pbf_update', options=dach)
        second = updates.submit('pbf_update', options=europe)
        with pytest.raises(ValueError, match='bereits'):
            updates.submit('pbf_update', options=dach)
        with pytest.raises(ValueError, match='bereits'):
            updates.submit('pbf_update')
    for job, region in [(first, 'europe/dach'), (second, 'europe')]:
        wait_for(lambda: updates.jobs[job['id']]['status'] == 'completed')
        assert job['regions'] == [region]
        assert updates.file(job['id'], 'output.log').read_text().splitlines()[:3] == [
            '--download', '--require-regions', region]


def test_single_update_checks_header_revision_and_feed(updates, monkeypatch):
    from io import BytesIO
    from flussdiagramme import admin_pbf
    directory = updates.project_root / 'var/pbf'
    file = local_file(updates)
    def state(url, timeout):
        assert url == 'https://download.geofabrik.de/europe/dach/updates/state.txt'
        return BytesIO(b'sequenceNumber=42\n')
    monkeypatch.setattr(admin_pbf, 'urlopen', state)
    assert admin_pbf.update_status(directory, **file) == dict(region='europe/dach', local=41, remote=42)
    def offline(*args, **kwargs):
        raise TimeoutError()
    monkeypatch.setattr(admin_pbf, 'urlopen', offline)
    assert admin_pbf.update_status(directory, **file)['remote'] is None
    for invalid in [dict(file, revision='old'), dict(file, name='../dach-latest.osm.pbf'),
                    local_file(updates, 'europe/france', 'example.org')]:
        with pytest.raises(ValueError):
            updates.submit('pbf_update', options=invalid)
