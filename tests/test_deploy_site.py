import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

spec = importlib.util.spec_from_file_location('deploy_site', Path(__file__).parents[1] / 'scripts/deploy-site.py')
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


def site(path, ids=('Q1',)):
    path.mkdir(exist_ok=True)
    (path / 'rivers').mkdir(exist_ok=True)
    (path / 'index.html').write_text('site')
    (path / 'web-index.json').write_text(json.dumps({'schema_version':1,'rivers':[[qid] for qid in ids],'tiles':[]}))
    for qid in ids:
        folder = path / 'rivers' / qid
        folder.mkdir(exist_ok=True)
        for name in ['river.json', qid+'.svg', qid+'.geojson']:
            (folder / name).write_text(name)
        (folder / '.render-state.json').write_text('private cache')
    return path


def local_remote(host, root, release, action):
    return subprocess.run([sys.executable,'-c',d.REMOTE,str(root),release,action],check=True,capture_output=True,text=True).stdout


def install_local_transport(monkeypatch):
    original = subprocess.run
    monkeypatch.setattr(d,'remote',local_remote)
    def execute(args, **kwargs):
        if args[0] != 'rsync':
            return original(args, **kwargs)
        converted = ['/usr/bin/rsync']
        skip = False
        for arg in args[1:]:
            if skip:
                skip = False
                continue
            if arg == '-e':
                skip = True
                continue
            converted.append(arg.split(':',1)[1] if arg.startswith('testhost:') else arg)
        return original(converted, **kwargs)
    monkeypatch.setattr(d.subprocess,'run',execute)


@pytest.mark.skipif(not shutil.which('rsync'), reason='rsync unavailable')
def test_atomic_switch_reuses_unchanged_content_and_excludes_removed_rivers(tmp_path,monkeypatch):
    install_local_transport(monkeypatch)
    source = site(tmp_path/'source', ('Q1','Q2'))
    root = tmp_path/'remote'
    d.deploy(source,'testhost',root)
    old = (root/'current').resolve()
    old_file = old/'rivers/Q1/Q1.svg'
    # Rewrite identical bytes: new mtime must not cause another transfer/copy.
    (source/'rivers/Q1/Q1.svg').write_text('Q1.svg')
    (source/'web-index.json').write_text(json.dumps({'schema_version':1,'rivers':[['Q1']],'tiles':[]}))
    d.deploy(source,'testhost',root)
    new = (root/'current').resolve()
    assert old != new and old.is_dir()
    assert len(json.loads((old/'web-index.json').read_text())['rivers']) == 2
    assert len(json.loads((new/'web-index.json').read_text())['rivers']) == 1
    assert old_file.stat().st_ino == (new/'rivers/Q1/Q1.svg').stat().st_ino
    assert not (new/'rivers/Q2').exists()
    assert not (new/'rivers/Q1/.render-state.json').exists()
    assert not (root/'upload.lock').exists()


@pytest.mark.skipif(not shutil.which('rsync'), reason='rsync unavailable')
def test_failed_transfer_keeps_current_and_releases_lock(tmp_path,monkeypatch):
    install_local_transport(monkeypatch)
    source = site(tmp_path/'source')
    root = tmp_path/'remote'
    d.deploy(source,'testhost',root)
    old = (root/'current').resolve()
    execute = d.subprocess.run
    def fail(args, **kwargs):
        if args[0]=='rsync':
            raise subprocess.CalledProcessError(7,args)
        return execute(args,**kwargs)
    monkeypatch.setattr(d.subprocess,'run',fail)
    with pytest.raises(subprocess.CalledProcessError) as error:
        d.deploy(source,'testhost',root)
    assert error.value.returncode==7
    assert (root/'current').resolve()==old
    assert not (root/'upload.lock').exists()


def test_remote_checksum_failure_cannot_publish(tmp_path):
    root = tmp_path/'remote'
    local_remote('testhost',root,'abcd','prepare')
    target = root/'releases/abcd'
    (target/'index.html').write_text('corrupt')
    (target/'upload-inventory.json').write_text(json.dumps({'index.html':'wrong'}))
    with pytest.raises(subprocess.CalledProcessError):
        local_remote('testhost',root,'abcd','publish')
    assert not (root/'current').exists()
    local_remote('testhost',root,'abcd','unlock')


def test_concurrent_upload_cannot_steal_lock(tmp_path):
    root=tmp_path/'remote'
    local_remote('testhost',root,'abcd','prepare')
    with pytest.raises(subprocess.CalledProcessError):
        local_remote('testhost',root,'efgh','prepare')
    assert (root/'upload.lock/owner').read_text()=='abcd'
    local_remote('testhost',root,'abcd','unlock')


def test_invalid_build_and_symlink_fail_before_remote_mutation(tmp_path,monkeypatch):
    source=site(tmp_path/'source')
    monkeypatch.setattr(d,'remote',lambda *args:pytest.fail('unexpected SSH'))
    (source/'rivers/Q1/Q1.svg').unlink()
    with pytest.raises(ValueError,match='fehlende Builddateien'):
        d.deploy(source,'testhost',tmp_path/'remote')
    (source/'rivers/Q1/Q1.svg').symlink_to(source/'index.html')
    with pytest.raises(ValueError,match='Symlinks'):
        d.deploy(source,'testhost',tmp_path/'remote')
