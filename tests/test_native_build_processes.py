"""Separate process lifetimes, verified handoff and recoverable finalization."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess

import pytest

from test_native_river_build import execute, worker, osmium
from test_native_website import configured, expected
from test_native_global_publication import checked_site, snapshot


def stage(worker, name, value):
    return subprocess.run([worker, '--native-build-stage', name], input=json.dumps(value),
                          text=True, capture_output=True, timeout=120)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_process_order_and_site_parity(worker, osmium, tmp_path):
    plan, root, source = configured(tmp_path, osmium)
    process = execute(worker, plan)
    report = checked_site(process, root)
    assert len(set(report['processes'].values())) == 3
    assert process.stderr.index('isolated models process exited') < process.stderr.index('isolated finalize process started')
    assert snapshot(root/'site') == expected(plan, root, source, report, tmp_path/'reference', osmium)
    assert not (root/'.native-finalization-result.json').exists()
    assert not report.get('finalization_pending')
    assert report['timings']['finalization_import_seconds'] > 0
    assert report['timings']['total_seconds'] >= report['timings']['finalization_seconds']
    before = snapshot(root/'site')
    plan['incremental'] = True
    resumed = checked_site(execute(worker, plan), root)
    assert resumed['cache']['reused'] == 1 and resumed['batches'] == []
    assert resumed['waterbodies']['cache_status'] == 'reused'
    assert resumed['publication']['cache_status'] == 'reused'
    assert snapshot(root/'site') == before


def test_failed_finalization_retains_checkpoint_and_incremental_recovers(worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium)
    assets = tmp_path/'assets'
    shutil.copytree(plan['website']['assets_path'], assets)
    plan['website']['assets_path'] = str(assets)
    original = (assets/'app.js').read_bytes()
    (assets/'app.js').unlink()
    failed = execute(worker, plan)
    assert failed.returncode != 0 and 'finalize process failed' in failed.stderr
    checkpoint = json.loads((root/'build-report.json').read_text())
    assert not checkpoint['completed'] and checkpoint['finalization_pending']
    assert (root/'rivers/Q1/river.json').is_file()
    assert not (root/'site').exists()
    (assets/'app.js').write_bytes(original)
    plan['incremental'] = True
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1
    assert 'finalization_signature' not in report
    assert 'finalization_input_signature' not in report


@pytest.mark.parametrize('damage', ['report', 'artifact', 'pbf'])
def test_handoff_rejects_changed_input(worker, osmium, tmp_path, damage):
    plan, root, source = configured(tmp_path, osmium)
    model = stage(worker, 'models', plan)
    assert model.returncode == 0, model.stderr
    report_path = root/'build-report.json'
    handoff = {'plan': plan, 'report_sha256': checksum(report_path)}
    if damage == 'report': report_path.write_text('{}')
    elif damage == 'artifact': (root/'rivers/Q1/river.json').write_text('changed')
    else: source.write_bytes(source.read_bytes()+b'changed')
    final = stage(worker, 'finalize', handoff)
    assert final.returncode != 0, final.stderr
    assert not (root/'site').exists()
    if damage != 'report': assert not json.loads(report_path.read_text())['completed']


def test_supervisor_lock_rejects_second_build(worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium)
    key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()
    path = root.parent/f'.native-run-{key}.lock'
    with path.open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = execute(worker, plan)
    assert result.returncode != 0 and 'build is locked' in result.stderr
    assert not root.exists()


def test_killed_finalizer_keeps_incomplete_report_and_can_resume(worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium)
    with subprocess.Popen([worker, '--build-rivers'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        process.stdin.write(json.dumps(plan)); process.stdin.close(); process.stdin = None
        lines = []
        for line in process.stderr:
            lines.append(line)
            if 'isolated finalize process started' in line:
                pid = int(line.strip().split('pid=')[1])
                os.kill(pid, signal.SIGKILL)
                break
        else: pytest.fail('missing finalization process: '+''.join(lines))
        _, errors = process.communicate(timeout=120)
        assert process.returncode != 0, errors
    checkpoint = json.loads((root/'build-report.json').read_text())
    assert checkpoint['finalization_pending'] and not checkpoint['completed']
    plan['incremental'] = True
    report = checked_site(execute(worker, plan), root)
    assert report['cache']['reused'] == 1


def test_model_process_failure_never_starts_finalizer(worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium)
    plan['osmium_command'] = '/bin/false'
    result = execute(worker, plan)
    assert result.returncode != 0
    assert 'models process failed' in result.stderr
    assert 'isolated finalize process started' not in result.stderr
    assert not root.exists()


def test_failed_rivers_still_finalize_before_exit_two(worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium, case='no_success')
    result = execute(worker, plan)
    report = checked_site(result, root, code=2)
    assert report['summary']['failed'] > 0
    assert report['completed'] and len(set(report['processes'].values())) == 3
