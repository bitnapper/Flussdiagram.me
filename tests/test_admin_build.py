"""Queue build scripts against isolated fixtures; never run a regional build."""
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import threading

import pytest

from flussdiagramme.admin_config import ConfigEditor
from flussdiagramme.admin_jobs import JobManager, pbf_update_lock
from flussdiagramme.admin_reports import AdminProject
from test_admin_console import project, wait_for


@pytest.fixture
def builds(project, tmp_path):
    root = tmp_path / 'checkout'; root.mkdir()
    output = root / 'dist-test'; shutil.copytree(project.root, output)
    (root / 'scripts').mkdir()
    (root / 'scripts/project-config.sh').write_text('# fixture\n')
    (root / 'scripts/build.sh').write_text('set -eu\n. "$FLUSSDIAGRAMME_CONFIG"\nprintf "args=%s\\noutput=%s\\njobs=%s\\n" "$*" "$BUILD_OUTPUT" "$BUILD_JOBS"\n')
    config = root / 'build.local.conf'
    config.write_text("PBF_REGIONS='europe/dach'\nBUILD_OUTPUT='dist-test'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\n")
    manager = JobManager(AdminProject(output, allow_missing=True), config=ConfigEditor(config, output), project_root=root)
    yield manager
    manager.close()


@pytest.mark.parametrize('mode', ['full', 'incremental'])
def test_build_modes_use_private_snapshot_and_fixed_script(builds, mode):
    job = builds.submit('build', options={'mode': mode, 'replace': mode == 'full'})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'completed')
    log = builds.file(job['id'], 'output.log').read_text()
    assert ('args=--incremental\n' if mode == 'incremental' else 'args=\n') in log
    assert f'output={builds.project.root}\n' in log and 'jobs=auto\n' in log
    config = builds.directory / job['id'] / 'build.conf'
    assert config.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError): builds.file(job['id'], 'build.conf')


def test_build_snapshot_survives_queued_config_edit(builds):
    with builds.condition:
        first = builds.submit('build', options={'mode': 'incremental'})
        with builds.config.path.open('a') as stream: stream.write('BUILD_JOBS=7\n')
        second = builds.submit('build', options={'mode': 'incremental'})
    wait_for(lambda: all(builds.jobs[j['id']]['status'] == 'completed' for j in (first, second)))
    assert 'jobs=auto' in builds.file(first['id'], 'output.log').read_text()
    assert 'jobs=7' in builds.file(second['id'], 'output.log').read_text()


@pytest.mark.parametrize('ident,options', [
    (None, {'mode': 'full'}), (None, {'mode': 'full', 'replace': 'yes'}),
    (None, {'mode': 'resume'}), ('Q1', {'mode': 'incremental'}),
    (None, {'mode': 'incremental', 'args': '--output /tmp/other'}),
])
def test_invalid_build_requests_rejected(builds, ident, options):
    with pytest.raises(ValueError): builds.submit('build', ident, options)


@pytest.mark.parametrize('change', ['different_output', 'missing_regions'])
def test_unusable_config_rejected_before_queueing(builds, change):
    text = builds.config.path.read_text()
    if change == 'different_output': text = text.replace('dist-test', 'dist-other')
    if change == 'missing_regions': text = text.replace('europe/dach', '')
    builds.config.path.write_text(text)
    with pytest.raises(ValueError): builds.submit('build', options={'mode': 'incremental'})
    assert not builds.listing()


def test_console_reloads_new_manifest_after_full_build(builds):
    script = ('import json; from pathlib import Path; '
        f'p=Path({str(builds.project.site / "manifest.json")!r}); '
        'p.write_text(json.dumps({"rivers":[]}))')
    (builds.project_root / 'scripts/build.sh').write_text(f'{shlex.quote(sys.executable)} -c {shlex.quote(script)}\n')
    job = builds.submit('build', options={'mode': 'full', 'replace': True})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'completed')
    assert not builds.project.entries


@pytest.mark.parametrize('manifest', ['valid', 'missing', 'invalid'])
def test_build_status_waits_for_manifest_reload(builds, monkeypatch, manifest):
    entered, release = threading.Event(), threading.Event()
    reload_project = builds.project.reload

    def delayed_reload():
        if threading.current_thread() is builds.thread and builds.jobs[builds.current]['returncode'] is not None:
            entered.set()
            assert release.wait(5)
        reload_project()

    monkeypatch.setattr(builds.project, 'reload', delayed_reload)
    path = shlex.quote(str(builds.project.site / 'manifest.json'))
    script = {'valid': """echo '{"rivers":[]}' > """, 'missing': 'rm ', 'invalid': 'echo invalid > '}
    (builds.project_root / 'scripts/build.sh').write_text(script[manifest] + path + '\n')
    job = builds.submit('build', options={'mode': 'full', 'replace': True})
    try:
        assert entered.wait(5)
        pending, = builds.listing()
        assert pending['returncode'] == 0 and pending['status'] == 'running'
        assert 'finished' not in pending and not pending['files']
        builds.cancel(job['id'])
        assert not builds.listing()[0].get('cancel_requested')
    finally:
        release.set()
    wait_for(lambda: builds.listing()[0].get('finished'))
    result, = builds.listing()
    if manifest == 'valid':
        assert result['status'] == 'completed' and not builds.project.entries
    else:
        assert result['status'] == 'failed' and 'Manifest' in result['error']
    saved, = json.loads((builds.directory / 'jobs.json').read_text())['jobs']
    assert saved['status'] == result['status'] and saved['finished'] == result['finished']


def test_build_child_can_acquire_its_native_lock(builds):
    script = ('import fcntl; '
        f'p=open({str(builds.project.root / ".native-build.lock")!r},"a+b"); '
        'fcntl.flock(p,fcntl.LOCK_EX|fcntl.LOCK_NB); print("exclusive lock acquired")')
    (builds.project_root / 'scripts/build.sh').write_text(f'{shlex.quote(sys.executable)} -c {shlex.quote(script)}\n')
    job = builds.submit('build', options={'mode': 'incremental'})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'completed')
    assert 'exclusive lock acquired' in builds.file(job['id'], 'output.log').read_text()


def test_active_native_build_blocks_cleanup(builds):
    with (builds.project.root / '.native-build.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        job = builds.submit('build', options={'mode': 'full', 'replace': True})
        wait_for(lambda: builds.jobs[job['id']]['status'] == 'failed')
    assert 'Build wird gerade' in builds.jobs[job['id']]['error']


def test_pbf_update_lock_blocks_build(builds):
    with pbf_update_lock(builds.project_root):
        job = builds.submit('build', options={'mode': 'incremental'})
        wait_for(lambda: builds.jobs[job['id']]['status'] == 'failed')
    assert 'anderen Konsole' in builds.jobs[job['id']]['error']


def test_cancel_build_preserves_log_and_console_without_manifest(builds):
    script = f'echo started; rm {shlex.quote(str(builds.project.site / "manifest.json"))}; sleep 30\n'
    (builds.project_root / 'scripts/build.sh').write_text(script)
    job = builds.submit('build', options={'mode': 'full', 'replace': True})
    wait_for(lambda: not (builds.project.site / 'manifest.json').exists())
    builds.cancel(job['id'])
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'cancelled')
    builds.project.reload()
    assert builds.project.rows == [] and builds.project.warnings
    reopened = AdminProject(builds.project.root, allow_missing=True)
    assert reopened.rows == []
    assert 'started' in builds.file(job['id'], 'output.log').read_text()


def test_empty_build_directory_can_switch_to_native_site(tmp_path):
    project = AdminProject(tmp_path, allow_missing=True)
    site = tmp_path / 'site'; site.mkdir()
    (site / 'manifest.json').write_text('{"rivers":[]}')
    project.reload()
    assert project.site == site and not project.warnings


@pytest.mark.parametrize('mode', ['full', 'incremental'])
@pytest.mark.parametrize('engine', ['rust'])
@pytest.mark.parametrize('shell', [False,True])
def test_real_build_script_cleanup_and_modes_with_fake_backend(builds, monkeypatch, mode, engine, shell):
    # Execute the unmodified operational script, substituting only the expensive backend.
    repo = Path(__file__).parents[1]
    root = builds.project_root
    (root / 'src/flussdiagramme').mkdir(parents=True)
    for relative in ('scripts/build.sh', 'scripts/project-config.sh',
                     'src/flussdiagramme/__init__.py', 'src/flussdiagramme/build_wrapper.py',
                     'src/flussdiagramme/build_locks.py',
                     'src/flussdiagramme/seo_reuse.py'):
        shutil.copyfile(repo / relative, root / relative)
    (root / 'scripts/notify-job.sh').write_text('while [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
    binary = root / 'fake-bin'; binary.mkdir()
    cargo = binary / 'cargo'
    cargo.write_text('#!/bin/sh\nexit 0\n')
    cargo.chmod(0o755)
    backend = binary / 'flussdiagramme-regional-build'
    backend.write_text(f'#!{sys.executable}\n' + '''import json,sys
from pathlib import Path
out=Path(sys.argv[sys.argv.index('--output')+1]); (out/'site').mkdir(parents=True,exist_ok=True)
(out/'site/manifest.json').write_text(json.dumps({'rivers':[]}))
(out/'build-report.json').write_text(json.dumps({'completed':True,'rivers':[]}))
print('BACKEND',*sys.argv[1:])
''')
    backend.chmod(0o700)
    worker = root / 'fake-worker'; worker.write_text('#!/bin/sh\nexit 0\n'); worker.chmod(0o700)
    runtime = root / 'runtime.json'; runtime.write_text('{}')
    with builds.config.path.open('a') as stream:
        stream.write(f'BUILD_RUST_COMMAND={worker}\nBUILD_RUNTIME_CONFIG={runtime}\n')
    text = builds.config.path.read_text().replace('BUILD_ENGINE=rust', f'BUILD_ENGINE={engine}')
    builds.config.path.write_text(text)
    if shell:
        with builds.config.path.open('a') as stream:
            stream.write('BUILD_JOBS=$(printf 2)\nBUILD_RUST_COMMAND="$PWD/fake-worker"\n')
    pbf = root / 'var/pbf/dach-latest.osm.pbf'; pbf.parent.mkdir(parents=True); pbf.write_bytes(b'fixture')
    old = builds.project.root / 'old.txt'; old.write_text('previous build')
    monkeypatch.setenv('PATH', str(binary) + os.pathsep + os.environ['PATH'])
    job = builds.submit('build', options={'mode': mode, 'replace': mode == 'full'})
    wait_for(lambda: builds.jobs[job['id']]['status'] in {'completed', 'failed'})
    log = builds.file(job['id'], 'output.log').read_text()
    assert builds.jobs[job['id']]['status'] == 'completed', log
    assert old.exists() == (mode == 'incremental')
    assert ('--incremental' in log) == (mode == 'incremental')
    assert '--build-engine ' + engine in log


def test_full_build_rejects_output_outside_checkout(builds):
    builds.project_root = builds.project_root.parent
    # Keep capability detection available, but make the cleanup location invalid.
    (builds.project_root / 'scripts').mkdir(exist_ok=True)
    (builds.project_root / 'scripts/build.sh').write_text('# fixture\n')
    (builds.project_root / 'scripts/project-config.sh').write_text('# fixture\n')
    builds.config.path.write_text(f"PBF_REGIONS='europe/dach'\nBUILD_OUTPUT='{builds.project.root}'\n")
    with pytest.raises(ValueError, match='direkt im Projekt'):
        builds.submit('build', options={'mode': 'full', 'replace': True})


def test_real_full_build_keeps_old_files_when_pbf_is_missing(builds):
    repo = Path(__file__).parents[1]
    for relative in ('scripts/build.sh', 'scripts/project-config.sh'):
        shutil.copyfile(repo / relative, builds.project_root / relative)
    worker=builds.project_root/'worker';worker.write_text('#!/bin/sh\nexit 0\n');worker.chmod(0o700)
    runtime=builds.project_root/'runtime.json';runtime.write_text('{}')
    with builds.config.path.open('a') as stream:stream.write(f'BUILD_RUST_COMMAND={worker}\nBUILD_RUNTIME_CONFIG={runtime}\n')
    marker = builds.project.root / 'keep.txt'; marker.write_text('old build')
    job = builds.submit('build', options={'mode': 'full', 'replace': True})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'failed')
    assert marker.read_text() == 'old build'
    assert 'PBF fehlt' in builds.file(job['id'], 'output.log').read_text()


def test_snapshot_values_are_shell_literals(builds, tmp_path):
    marker = tmp_path / 'must-not-exist'
    value = f'$(touch {marker})'
    with builds.config.path.open('a') as stream:
        stream.write('BUILD_CATCHMENT_CACHE=' + shlex.quote(value) + '\n')
    (builds.project_root / 'scripts/build.sh').write_text('. "$FLUSSDIAGRAMME_CONFIG"; printf "%s" "$BUILD_CATCHMENT_CACHE"\n')
    job = builds.submit('build', options={'mode': 'incremental'})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'completed')
    assert builds.file(job['id'], 'output.log').read_text() == value
    assert not marker.exists()


def test_console_can_start_with_missing_output_directory(tmp_path, monkeypatch):
    from flussdiagramme import admin_console
    output = tmp_path / 'dist-new'
    def stop(project, jobs, *args, **kwargs):
        assert project.rows == [] and project.warnings
        raise KeyboardInterrupt
    monkeypatch.setattr(admin_console, 'AdminServer', stop)
    admin_console.main(['--output', str(output), '--config', str(tmp_path / 'build.conf'), '--no-browser'])
    assert output.is_dir()


def test_zero_exit_without_manifest_is_not_reported_as_completed(builds):
    (builds.project_root / 'scripts/build.sh').write_text(f'rm {shlex.quote(str(builds.project.site / "manifest.json"))}\n')
    job = builds.submit('build', options={'mode': 'full', 'replace': True})
    wait_for(lambda: builds.jobs[job['id']]['status'] == 'failed')
    assert 'ohne Manifest' in builds.jobs[job['id']]['error']


def shell_configuration(builds, extra=''):
    shutil.copyfile(Path(__file__).parents[1] / 'scripts/project-config.sh',
                    builds.project_root / 'scripts/project-config.sh')
    with builds.config.path.open('a') as stream:
        stream.write('BUILD_JOBS=$(printf 2)\nBUILD_RUST_COMMAND="$PWD/bin/worker"\n' + extra)


@pytest.mark.parametrize('mode', ['full','incremental'])
def test_shell_config_is_resolved_once_inside_job_and_preserves_environment(builds, mode):
    marker = builds.project_root / 'evaluated'
    shell_configuration(builds, f'printf x >> {shlex.quote(str(marker))}\necho config-banner\nEXTRA_SETTING=preserved\n')
    assert not builds.config.snapshot()['read_only'] and not marker.exists()
    with (builds.project_root / 'scripts/build.sh').open('a') as stream:
        stream.write('printf "extra=%s\\nworker=%s\\n" "$EXTRA_SETTING" "$BUILD_RUST_COMMAND"\n')
    with builds.condition:
        job=builds.submit('build',options={'mode':mode,'replace':mode=='full'})
        assert not marker.exists()
        builds.config.path.write_text('exit 73\n')
    wait_for(lambda: builds.jobs[job['id']]['status'] in {'completed','failed'})
    assert builds.jobs[job['id']]['status']=='completed', builds.jobs[job['id']]
    assert marker.read_text()=='x'
    log=builds.file(job['id'],'output.log').read_text()
    assert 'config-banner' in log and 'jobs=2' in log
    assert 'extra=preserved' in log and f'worker={builds.project_root}/bin/worker' in log
    assert ('args=--incremental\n' if mode=='incremental' else 'args=\n') in log
    for name in ('build-source.conf','build.conf'):
        path=builds.directory / job['id'] / name
        assert path.stat().st_mode & 0o777 == 0o600
        with pytest.raises(ValueError): builds.file(job['id'],name)


@pytest.mark.parametrize('mode', ['full','incremental'])
def test_shell_output_mismatch_fails_before_build_or_cleanup(builds, mode):
    shell_configuration(builds, 'target=dist-other\nBUILD_OUTPUT="$target"\n')
    marker=builds.project.root/'keep'; marker.write_text('old build')
    started=builds.project_root/'started'
    (builds.project_root/'scripts/build.sh').write_text(f'touch {shlex.quote(str(started))}\n')
    job=builds.submit('build',options={'mode':mode,'replace':mode=='full'})
    wait_for(lambda: builds.jobs[job['id']]['status']=='failed')
    assert marker.read_text()=='old build' and not started.exists()
    assert 'BUILD_OUTPUT muss dem geöffneten Build entsprechen' in builds.file(job['id'],'output.log').read_text()


def test_shell_errors_are_visible_in_job_log(builds):
    shell_configuration(builds,'echo configuration-failed >&2\nexit 17\n')
    job=builds.submit('build',options={'mode':'incremental'})
    wait_for(lambda: builds.jobs[job['id']]['status']=='failed')
    assert builds.jobs[job['id']]['returncode']==17
    assert 'configuration-failed' in builds.file(job['id'],'output.log').read_text()


def test_shell_config_resolution_can_be_cancelled_before_build(builds):
    shell_configuration(builds,'echo evaluation-started\nsleep 30\n')
    job=builds.submit('build',options={'mode':'incremental'})
    log=builds.directory/job['id']/'output.log'
    wait_for(lambda: log.exists() and 'evaluation-started' in log.read_text())
    builds.cancel(job['id'])
    wait_for(lambda: builds.jobs[job['id']]['status']=='cancelled')
    assert not (builds.directory/job['id']/'build.conf').exists()


def test_shell_exit_zero_does_not_report_an_unstarted_build_as_completed(builds):
    shell_configuration(builds,'exit 0\n')
    job=builds.submit('build',options={'mode':'incremental'})
    wait_for(lambda: builds.jobs[job['id']]['status']=='failed')
    assert 'Build wurde nicht gestartet' in builds.file(job['id'],'output.log').read_text()


def test_form_override_of_dynamic_config_is_used_by_next_build(builds):
    shell_configuration(builds)
    saved=builds.config.save(builds.config.snapshot()['revision'],{'BUILD_JOBS':'3'})
    assert not saved['read_only']
    job=builds.submit('build',options={'mode':'incremental'})
    wait_for(lambda: builds.jobs[job['id']]['status'] in {'completed','failed'})
    log=builds.file(job['id'],'output.log').read_text()
    assert builds.jobs[job['id']]['status']=='completed', log
    assert 'jobs=3' in log
