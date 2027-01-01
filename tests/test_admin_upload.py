"""Run the operational uploader with a local rsync substitute, never an SSH connection."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

from flussdiagramme.admin_jobs import JobManager
from test_admin_console import project, wait_for


@pytest.fixture
def uploads(project, tmp_path, monkeypatch):
    root = tmp_path / 'checkout'; (root / 'scripts').mkdir(parents=True)
    repo = Path(__file__).parents[1]
    (root / 'src/flussdiagramme').mkdir(parents=True)
    for name in ('scripts/upload.sh', 'scripts/upload-excludes.txt', 'scripts/project-config.sh', 'src/flussdiagramme/build_locks.py'):
        shutil.copyfile(repo / name, root / name)
    # The console must choose its opened site even with a different operator config.
    (root / 'build.local.conf').write_text('echo WRONG_CONFIG; exit 73\n')
    (project.site / 'web-index.json').write_text('{}')
    binary = tmp_path / 'bin'; binary.mkdir()
    rsync = binary / 'rsync'
    rsync.write_text(f'#!{sys.executable}\n' + '''import json,os,sys,time
print(json.dumps(sys.argv[1:]),flush=True)
print('RSYNC started',flush=True)
if os.environ.get('TEST_UPLOAD_WAIT'): time.sleep(30)
sys.exit(int(os.environ.get('TEST_UPLOAD_EXIT','0')))
''')
    rsync.chmod(0o700)
    monkeypatch.setenv('PATH', str(binary) + os.pathsep + os.environ['PATH'])
    manager = JobManager(project, project_root=root)
    yield manager
    manager.close()


@pytest.mark.parametrize('dry_run', [True, False])
def test_upload_uses_real_script_fixed_public_tree_and_batch_ssh(uploads, dry_run):
    job = uploads.submit('upload', options={'dry_run':dry_run})
    wait_for(lambda: uploads.jobs[job['id']]['status'] in {'completed','failed'})
    assert uploads.jobs[job['id']]['status'] == 'completed', uploads.jobs[job['id']]
    log = uploads.file(job['id'],'output.log').read_text()
    args = json.loads(log.splitlines()[0])
    assert args[-2] == str(uploads.project.site) + '/'
    assert args[-1] == 'burnus.net:/jails/flussdiagramme/usr/local/www/'
    assert ('--dry-run' in args) is dry_run
    assert ('--itemize-changes' in args) is dry_run
    assert args[args.index('-e')+1] == 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes'
    assert ('--info=progress2' in args) is not dry_run
    assert {'--checksum', '--omit-dir-times', '--delay-updates', '--delete-delay'} <= set(args)
    assert '--exclude=/build-report.json' in args
    assert {'--exclude=/manifest.json', '--exclude=/catalogue.geojson'} <= set(args)
    assert 'WRONG_CONFIG' not in log
    config = uploads.directory / job['id'] / 'upload.conf'
    assert config.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError): uploads.file(job['id'],'upload.conf')


@pytest.mark.parametrize('ident,options', [(None,{}), (None,{'dry_run':'false'}),
    ('Q1',{'dry_run':True}), (None,{'dry_run':True,'source':'/tmp/other'}),
    (None,{'dry_run':False,'destination':'other:/path'})])
def test_upload_rejects_arbitrary_sources_destinations_and_options(uploads, ident, options):
    with pytest.raises(ValueError): uploads.submit('upload',ident,options)


def test_incomplete_native_site_is_not_uploaded_from_old_root(uploads):
    (uploads.project.site / 'web-index.json').unlink()
    (uploads.project.root / 'web-index.json').write_text('{}')
    with pytest.raises(ValueError): uploads.submit('upload',options={'dry_run':False})
    assert not uploads.listing()


def test_upload_cannot_be_queued_twice(uploads):
    with uploads.condition:
        uploads.submit('upload',options={'dry_run':True})
        with pytest.raises(ValueError,match='Upload wartet bereits'):
            uploads.submit('upload',options={'dry_run':False})


def test_running_upload_holds_build_lock_and_can_be_cancelled(uploads, monkeypatch):
    monkeypatch.setenv('TEST_UPLOAD_WAIT','1')
    job = uploads.submit('upload',options={'dry_run':False})
    path = uploads.directory / job['id'] / 'output.log'
    wait_for(lambda: path.exists() and 'RSYNC started' in path.read_text())
    with pytest.raises(ValueError,match='Upload wartet bereits'):
        uploads.submit('upload',options={'dry_run':True})
    with (uploads.project.root / '.native-build.lock').open('a+b') as lock:
        with pytest.raises(BlockingIOError): fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    uploads.cancel(job['id'])
    wait_for(lambda: uploads.jobs[job['id']]['status'] == 'cancelled')
    with (uploads.project.root / '.native-build.lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    monkeypatch.delenv('TEST_UPLOAD_WAIT')
    next_job = uploads.submit('upload',options={'dry_run':True})
    wait_for(lambda: uploads.jobs[next_job['id']]['status'] == 'completed')


def test_external_build_blocks_upload(uploads):
    with (uploads.project.root / '.native-build.lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        job = uploads.submit('upload',options={'dry_run':True})
        wait_for(lambda: uploads.jobs[job['id']]['status'] == 'failed')
    assert 'Build wird gerade' in uploads.jobs[job['id']]['error']


def test_ssh_or_rsync_error_marks_upload_failed(uploads, monkeypatch):
    monkeypatch.setenv('TEST_UPLOAD_EXIT','255')
    job = uploads.submit('upload',options={'dry_run':False})
    wait_for(lambda: uploads.jobs[job['id']]['status'] == 'failed')
    assert uploads.jobs[job['id']]['returncode'] == 255
    assert 'RSYNC started' in uploads.file(job['id'],'output.log').read_text()
