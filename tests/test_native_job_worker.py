"""Private pool workers reuse clean jobs and retire failures before the next river."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import multiprocessing
import os
import queue
import sys
import pytest

from riverfahrplan import regional
from riverfahrplan.native_job_worker import NativeJobWorker, RETAINED_COUNTERS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_native_regional_driver import artifacts, data


@pytest.fixture
def subset(worker, tmp_path):
    dataset = data()
    path = tmp_path/'subset.json'
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', dataset)
        session.dataset_subset_file('source', path, node_ids=list(dataset.nodes),
                                    way_ids=list(dataset.ways), relation_ids=list(dataset.relations))
    return path, dataset


def test_lazy_reuse_and_empty_retained_state(worker, subset):
    owner = NativeJobWorker([worker], 64*1024**2)
    assert owner.session is None
    sessions = []
    try:
        for i in range(3):
            with owner.job() as (session, info):
                sessions.append(session)
                session.import_subset_file('river', subset[0])
                session.put('model', {'job': i})
                session.drop('model')
            assert info['job_in_generation'] == i+1
            assert info['reused'] == (i > 0)
            assert info['reusable_after_job'] is True
            assert info['retained_after_job'] == dict.fromkeys(RETAINED_COUNTERS, 0)
            assert session.stats()['retained_json_limit'] == 64*1024**2
        assert len({id(s) for s in sessions}) == 1
    finally:
        owner.close()
    assert sessions[0].process.poll() == 0


@pytest.mark.parametrize('failure', ['exception', 'operation', 'crash', 'timeout', 'leak', 'cleanup'])
def test_failed_job_retires_worker_and_next_job_starts_clean(failure, worker, subset, monkeypatch):
    owner = NativeJobWorker([worker], 64*1024**2)
    try:
        with pytest.raises(RuntimeError if failure == 'exception' else ValueError):
            with owner.job() as (failed, info):
                failed.import_subset_file('river', subset[0])
                if failure == 'exception':
                    raise RuntimeError('original job error')
                if failure == 'operation':
                    failed.call('--unsupported', {})
                if failure == 'crash':
                    failed.process.kill(); failed.process.wait(); failed.stats()
                if failure == 'timeout':
                    def missing(**kwargs):
                        raise queue.Empty
                    monkeypatch.setattr(failed._responses, 'get', missing)
                    failed.operation({'op':'stats'}, timeout=.01)
                if failure == 'leak':
                    failed.put('leaked-model', 1)
                if failure == 'cleanup':
                    def broken(*args):
                        raise ValueError('cleanup failed')
                    monkeypatch.setattr(failed, 'drop', broken)
        assert failed.process.poll() is not None and owner.session is None
        with owner.job() as (fresh, info):
            assert fresh is not failed
            fresh.import_subset_file('river', subset[0])
        assert info['generation'] == 2 and not info['reused']
        assert info['retained_after_job'] == dict.fromkeys(RETAINED_COUNTERS, 0)
    finally:
        owner.close()


def test_dead_worker_between_jobs_is_replaced(worker):
    owner = NativeJobWorker([worker], 1024)
    try:
        with owner.job() as (session, info):
            pass
        session.process.kill(); session.process.wait()
        with owner.job() as (fresh, info):
            assert fresh is not session
        assert info['generation'] == 2 and info['job_in_generation'] == 1
    finally:
        owner.close()


def test_error_payload_preserves_error_and_retires(worker, subset, monkeypatch):
    owner = NativeJobWorker([worker], 64*1024**2)
    monkeypatch.setattr(regional, '_native_job_worker', owner)
    sessions = []
    def render(*args, **kwargs):
        sessions.append(kwargs['rust_command'])
        if len(sessions) == 1:
            sessions[-1].put('orphaned-model', 1)
            return {'status':'error','message':'original error'}, [], 0., None, {}
        return {'status':'ok'}, [], 0., None, {}
    monkeypatch.setattr(regional, '_render_river_case', render)
    options = dict(worker_argv=[worker], cache_limit_bytes=64*1024**2, subset_file=subset[0])
    try:
        failed = regional._render_native_regional_case(**options)[0]
        assert failed['message'] == 'original error'
        assert not failed['_native_worker']['reusable_after_job']
        assert sessions[0].process.poll() == 0
        good = regional._render_native_regional_case(**options)[0]
        assert good['_native_worker']['generation'] == 2
        assert sessions[1] is not sessions[0]
    finally:
        owner.close()


def test_configuration_and_owner_are_checked(worker, monkeypatch):
    owner = NativeJobWorker([worker], 1024)
    monkeypatch.setattr(regional, '_native_job_worker', owner)
    with pytest.raises(ValueError, match='configuration'):
        regional._render_native_regional_case(worker_argv=[worker], cache_limit_bytes=2048, subset_file='unused')
    owner.owner = -1
    with pytest.raises(ValueError, match='after fork'):
        with owner.job():
            pytest.fail('foreign process')
    assert owner.session is None


def test_spawned_reuse_restart_and_finalization(worker, subset, tmp_path):
    path, dataset = subset
    results = []
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn'),
                             initializer=regional._initialize_native_job_worker,
                             initargs=([worker],64*1024**2)) as pool:
        for i, identity in enumerate(['QTEST','QMISSING','QOTHER','QTEST']):
            payload = pool.submit(regional._render_native_regional_case, identity, dataset,
                tmp_path/str(i), 'metro', 'uniform', None, worker_argv=[worker],
                cache_limit_bytes=64*1024**2, subset_file=path).result(timeout=60)
            results.append(payload[0])
    assert [r['status'] for r in results] == ['ok','error','ok','ok']
    infos = [r['_native_worker'] for r in results]
    assert infos[0]['worker_pid'] == infos[1]['worker_pid']
    assert infos[2]['worker_pid'] == infos[3]['worker_pid']
    assert infos[0]['worker_pid'] != infos[2]['worker_pid']
    assert len({i['process_pid'] for i in infos}) == 1
    assert [i['generation'] for i in infos] == [1,1,2,2]
    assert [i['reused'] for i in infos] == [False,True,False,True]
    assert all(infos[i]['retained_after_job'] == dict.fromkeys(RETAINED_COUNTERS,0) for i in [0,2,3])
    assert artifacts(tmp_path/'0') == artifacts(tmp_path/'3')
    for pid in {i['worker_pid'] for i in infos}:
        with pytest.raises(ProcessLookupError):
            os.kill(pid,0)


def test_reuse_requires_native_region(tmp_path):
    with pytest.raises(ValueError, match='regional-backend native'):
        regional.build_regional_site(data(), tmp_path/'site', tmp_path/'web', native_worker_reuse=True)
    assert not (tmp_path/'site').exists()


def test_cli_validation_precedes_input(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['regional','--build-engine','python','--pbf-input',str(tmp_path/'absent.pbf'),
                                    '--output',str(tmp_path/'site'),'--native-worker-reuse'])
    with pytest.raises(SystemExit) as error:
        regional.main()
    assert error.value.code == 2
    assert not (tmp_path/'site').exists()
