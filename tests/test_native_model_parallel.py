"""Bounded native thread waves, deterministic budgets and publication parity."""
from copy import deepcopy
import gzip
import json
import pytest

from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_batch import main as batch_main
from riverfahrplan import regional
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_batch import prepare, job, STAGES
from test_native_regional_driver import data, build, boundary
from test_regional_model_batch import public_files, semantic


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
@pytest.mark.parametrize('workers',[2,4])
@pytest.mark.parametrize('graph',[False,True])
def test_parallel_results_equal_serial(name,filename,identity,old,workers,graph,worker):
    with RustWorkerSession(worker) as s:
        s.put('caller',{'keep':True})
        before=prepare(s,reference.load_case(filename,old))
        serial=s.dataset_regional_model_batch('region',[job(identity,'serial')],include_graph=graph)
        expected=s.get('serial');s.drop('serial')
        rows=s.dataset_regional_model_batch('region',[job(identity,f'parallel{i}') for i in range(5)],
            include_graph=graph,workers=workers)
        assert rows['execution']=='parallel' and rows['schema_version']==86
        assert 1 <= rows['parallel']['max_active_workers'] <= workers
        assert rows['parallel']['waves']==(5+workers-1)//workers
        assert rows['parallel']['thread_policy']=='reuse_per_batch'
        assert rows['parallel']['threads_started']==workers
        for slot in range(workers):
            assert len({r['parallel']['thread_id'] for r in rows['jobs'] if r['parallel']['slot']==slot})==1
        for row in rows['jobs']:
            assert row['status']=='ok',row
            assert s.get(row['retained']['key'])==expected
            assert row['parallel']['started_seconds'] <= row['parallel']['finished_seconds']
            s.drop(row['retained']['key'])
        assert s.stats()==before
        assert s.get('caller')=={'keep':True}


def test_actual_overlap_weighted_shares_and_error_order(worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,data())
        jobs=[job('QTEST','a'),job('QOTHER','b'),job('QMISSING','missing'),job('QTEST','c')]
        response=s.dataset_regional_model_batch('region',jobs,workers=2,include_graph=True)
        assert [r['river_id'] for r in response['jobs']]==[j['river_id'] for j in jobs]
        assert [r['status'] for r in response['jobs']]==['ok','ok','error','ok']
        assert response['parallel']['max_active_workers']==2
        assert response['parallel']['budget_policy']=='dataset_weighted_per_wave'
        first,second=response['jobs'][:2]
        assert first['parallel']['thread_id']!=second['parallel']['thread_id']
        assert max(first['parallel']['started_seconds'],second['parallel']['started_seconds']) < min(
            first['parallel']['finished_seconds'],second['parallel']['finished_seconds'])
        available=before['retained_json_limit']-sum(before[k] for k in (
            'retained_json_bytes','retained_dataset_estimated_bytes','retained_regional_index_estimated_bytes'))
        assert first['parallel']['lane_limit_bytes']+second['parallel']['lane_limit_bytes']==available
        retained=first['retained']['bytes']+second['retained']['bytes']
        assert sum(r['parallel']['lane_limit_bytes'] for r in response['jobs'][2:])==available-retained
        assert response['jobs'][2]['error']['phase']=='start'
        assert 'start' in response['jobs'][2]['phase_seconds']
        assert s.get('a')==s.get('c')
        for key in ('a','b','c'):s.drop(key)
        assert s.stats()==before


@pytest.mark.parametrize('stage',STAGES)
def test_parallel_phase_errors_clean_all_lanes(stage,worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,data());operation=s.operation
        def broken(packet,**kwargs):
            packet['configuration'][stage]['schema_version']=0
            return operation(packet,**kwargs)
        s.operation=broken
        rows=s.dataset_regional_model_batch('region',[job(key=f'r{i}') for i in range(5)],workers=2)['jobs']
        assert all(row['status']=='error' and row['error']['phase']==stage for row in rows)
        s.operation=operation
        assert s.stats()==before
        assert s.dataset_regional_model_batch('region',[job()],workers=2)['jobs'][0]['status']=='ok'
        s.drop('result');assert s.stats()==before


def test_tight_parallel_partitions_are_deterministic_and_serial_still_works(worker):
    with RustWorkerSession(worker) as s:
        prepare(s,data());s.dataset_regional_subset('region','QTEST',save_as='single')
        peak=0
        for stage in STAGES:
            if stage=='start':s.dataset_model_start('single','QTEST',save_as='model')
            else:getattr(s,'dataset_model_'+stage)('single','model',save_as='model')
            stats=s.stats();peak=max(peak,sum(stats[k] for k in (
                'retained_json_bytes','retained_dataset_estimated_bytes','retained_regional_index_estimated_bytes')))
    with RustWorkerSession(worker,cache_limit_bytes=peak+1024) as s:
        before=prepare(s,data());signatures=[]
        for repeat in range(2):
            rows=s.dataset_regional_model_batch('region',[job(key=f'r{i}') for i in range(4)],workers=2)['jobs']
            assert any(row['status']=='error' for row in rows)
            signatures.append([(r['status'],r.get('error')) for r in rows])
            for row in rows:
                if row['status']=='ok':s.drop(row['retained']['key'])
            assert s.stats()==before
        assert signatures[0]==signatures[1]
        row=s.dataset_regional_model_batch('region',[job()])['jobs'][0]
        assert row['status']=='ok'
        s.drop('result');assert s.stats()==before


@pytest.mark.parametrize('workers',[0,33,-1,True,1.5])
def test_invalid_workers_before_request(workers,worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,data())
        with pytest.raises(ValueError,match='workers'):
            s.dataset_regional_model_batch('region',[job()],workers=workers)
        assert s.stats()==before


@pytest.mark.parametrize('workers,schema',[(0,86),(33,86),(2,85),(1,86)])
def test_raw_packet_preflight_preserves_foreign_handles(workers,schema,worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,data());operation=s.operation;packets=[]
        s.operation=lambda packet,**kwargs:packets.append(packet)
        s.dataset_regional_model_batch('region',[job()],workers=2);s.operation=operation
        packet=packets[0];packet['workers']=workers;packet['schema_version']=schema
        with pytest.raises(ValueError):s.operation(packet)
        assert s.stats()==before


def test_parallel_empty_batch(worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,data())
        result=s.dataset_regional_model_batch('region',[],workers=32)
        assert result['jobs']==[] and result['parallel']['max_active_workers']==0
        assert result['parallel']['threads_started']==0
        assert s.stats()==before


@pytest.mark.parametrize('workers,size',[(2,4),(4,4),(2,1)])
@pytest.mark.parametrize('pbf',[False,True])
def test_website_parallel_parity_and_cache(workers,size,pbf,worker,osmium,tmp_path):
    dataset=data();original=deepcopy(dataset.to_overpass_json());options={'boundary_dataset':boundary(),'standalone_svg':True}
    if pbf:
        source=pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/'input.pbf',osmium)
        options.update(native_region_pbf_paths=[source],osmium_command=osmium,structural_qa_backend='rust')
        dataset=None
    expected=build(dataset,tmp_path/'serial',worker,retained=True,native_model_batch_size=size,**options)
    with RustWorkerSession(worker) as s:
        s.put('caller',{'keep':True});before=s.stats()
        actual=build(dataset,tmp_path/'parallel',s,retained=True,native_model_batch_size=size,
            native_model_workers=workers,incremental=True,**options)
        assert s.stats()==before
        details=json.loads(gzip.decompress((tmp_path/'parallel/build-metrics-details.json.gz').read_bytes()))
        assert details['native_model_threads_started']==2
        def forbidden(*a,**k):raise AssertionError('Cached parallel models recomputed')
        s.dataset_regional_model_batch=forbidden
        assert build(dataset,tmp_path/'parallel',s,retained=True,native_model_batch_size=size,
            native_model_workers=workers,incremental=True,**options)['summary']['reused_rivers']==2
    assert semantic(expected)==semantic(actual)
    assert public_files(tmp_path/'serial')==public_files(tmp_path/'parallel')
    assert data().to_overpass_json()==original


def test_parallel_cli_export_and_report(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    output=tmp_path/'models'
    assert batch_main(['--pbf-input',str(source),'--rust-command',worker,'--osmium-command',osmium,
        '--river-id','QTEST','--river-id','QMISSING','--river-id','QOTHER','--include-graph',
        '--native-model-workers','2','--output-dir',str(output)])==1
    report=json.loads((output/'batch-report.json').read_text())
    assert report['execution']=='parallel' and report['schema_version']==86
    assert report['native_model_threads_started']==2
    assert report['summary']=={'ok':2,'error':1}
    assert all(v==0 for v in report['retained_after_export'].values())


@pytest.mark.parametrize('workers,size',[(0,2),(33,2),(True,2),(1.5,2),(2,0)])
def test_regional_worker_validation_before_source(workers,size,worker,tmp_path):
    with pytest.raises(ValueError,match='native_model_workers'):
        build(data(),tmp_path/'site',worker,retained=True,native_model_batch_size=size,native_model_workers=workers)
    assert not (tmp_path/'site').exists()


@pytest.mark.parametrize('workers,size',[('0','2'),('33','2'),('2','0')])
def test_regional_cli_threads_checked_before_input(workers,size,worker,tmp_path,monkeypatch):
    import sys
    monkeypatch.setattr(sys,'argv',['regional','--build-engine','python','--rust-command',worker,'--model-backend','native',
        '--regional-backend','native','--jobs','1','--pbf-input',str(tmp_path/'missing.pbf'),
        '--output',str(tmp_path/'site'),'--native-model-workers',workers,'--native-model-batch-size',size])
    with pytest.raises(SystemExit) as exc:regional.main()
    assert exc.value.code==2 and not (tmp_path/'site').exists()


def test_parallel_timeout_has_no_retry(worker,monkeypatch):
    import queue
    with RustWorkerSession(worker) as s:
        prepare(s,data())
        def timeout(*args,**kwargs):raise queue.Empty
        monkeypatch.setattr(s._responses,'get',timeout)
        with pytest.raises(ValueError,match='timed out'):
            s.dataset_regional_model_batch('region',[job(),job(key='second')],workers=2)
        assert s.process.poll() is not None


def test_repeated_concurrent_proj_version_reads(worker):
    # proj_info rewrites shared version storage; repeated small jobs exercise
    # call/borrow races that do not reliably appear in one large model run.
    for filename,identity in [('muehlengraben_terminal_and_lake.json','Q89992007'),
                              ('multiway_side_stream.json','QTEST')]:
        with RustWorkerSession(worker) as s:
            before=prepare(s,reference.load_case(filename,False))
            for repeat in range(20):
                rows=s.dataset_regional_model_batch('region',[
                    job(identity,f'stress{i}') for i in range(8)],workers=4)['jobs']
                assert all(row['status']=='ok' for row in rows),rows
                for row in rows:s.drop(row['retained']['key'])
                assert s.stats()==before


@pytest.mark.parametrize('reverse',[False,True])
def test_large_dataset_uses_more_than_equal_share_without_retry(reverse,worker):
    dataset=data()
    for way in dataset.ways.values():
        way.tags['note']='x'*(200000 if way.osm_id < 100000 else 20000)
    identities=['QTEST','QOTHER']
    with RustWorkerSession(worker) as s:
        stats=prepare(s,dataset)
        source=sum(stats[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes',
            'retained_regional_index_estimated_bytes'))
        estimates={}
        expected={}
        for identity in identities:
            estimates[identity]=s.dataset_regional_subset('region',identity,save_as='subset')['estimated_bytes']
            s.drop('subset')
            row=s.dataset_regional_model_batch('region',[job(identity) ])['jobs'][0]
            assert row['status']=='ok',row
            expected[identity]=s.get('result');s.drop('result')
    available=sum(estimates.values())*18//10
    assert estimates['QTEST'] > available//2  # the old policy rejected selection
    if reverse:identities.reverse()
    with RustWorkerSession(worker,cache_limit_bytes=source+available) as s:
        before=prepare(s,dataset)
        signatures=[]
        for repeat in range(2):
            rows=s.dataset_regional_model_batch('region',[
                job(identity,f'r{i}') for i,identity in enumerate(identities)],workers=2)['jobs']
            assert all(row['status']=='ok' for row in rows),rows
            assert sum(row['parallel']['lane_limit_bytes'] for row in rows)==available
            for row in rows:
                assert row['parallel']['dataset_estimated_bytes']==estimates[row['river_id']]
                assert s.get(row['retained']['key'])==expected[row['river_id']]
                s.drop(row['retained']['key'])
            signatures.append([(r['status'],r['parallel']['lane_limit_bytes']) for r in rows])
            assert s.stats()==before
        assert signatures[0]==signatures[1]


def test_oversized_selection_does_not_reserve_budget_or_block_later_job(worker):
    dataset=data()
    for way in dataset.ways.values():
        if way.osm_id < 100000:way.tags['note']='x'*200000
    with RustWorkerSession(worker) as s:
        before=prepare(s,dataset)
        source=sum(before[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes',
            'retained_regional_index_estimated_bytes'))
    with RustWorkerSession(worker,cache_limit_bytes=source+100000) as s:
        before=prepare(s,dataset)
        for repeat in range(2):
            rows=s.dataset_regional_model_batch('region',[
                job('QTEST','large'),job('QOTHER','small'),job('QOTHER','later')],workers=2)['jobs']
            assert rows[0]['error']['phase']=='selection' and 'parallel' not in rows[0]
            assert rows[1]['status']=='ok',rows
            assert rows[1]['parallel']['lane_limit_bytes']==100000
            assert rows[2]['status']=='ok',rows
            assert rows[2]['parallel']['slot']==0 and rows[2]['parallel']['wave']==2
            assert rows[2]['parallel']['thread_id']!=rows[1]['parallel']['thread_id']
            s.drop('small');s.drop('later')
            assert s.drop('large')['dropped'] is False
            assert s.stats()==before


@pytest.mark.parametrize('workers',[2,4])
def test_threads_reused_after_item_errors_but_joined_between_requests(workers,worker):
    identities=['QTEST','QOTHER','QMISSING','QTEST','QOTHER','QTEST','QOTHER','QMISSING','QTEST']
    with RustWorkerSession(worker) as s:
        s.put('caller',{'keep':True})
        before=prepare(s,data());previous=set()
        for repeat in range(3):
            response=s.dataset_regional_model_batch('region',[
                job(identity,f'r{i}') for i,identity in enumerate(identities)],workers=workers)
            rows=response['jobs']
            for wave in range(2,response['parallel']['waves']+1):
                previous_end=max(row['parallel']['finished_seconds'] for row in rows if row['parallel']['wave']==wave-1)
                next_start=min(row['parallel']['started_seconds'] for row in rows if row['parallel']['wave']==wave)
                assert previous_end<=next_start
            ids={row['parallel']['thread_id'] for row in rows}
            assert len(ids)==workers and ids.isdisjoint(previous)
            assert response['parallel']['threads_started']==workers
            previous|=ids
            for slot in range(workers):
                assert len({row['parallel']['thread_id'] for row in rows if row['parallel']['slot']==slot})==1
            for identity,row in zip(identities,rows):
                assert row['river_id']==identity
                if identity=='QMISSING':
                    assert row['status']=='error' and row['error']['phase']=='start'
                else:
                    assert row['status']=='ok',row
                    s.drop(row['retained']['key'])
            assert s.get('caller')=={'keep':True}
            assert s.stats()==before


def test_all_selection_rejections_start_no_threads(worker):
    with RustWorkerSession(worker) as s:
        stats=prepare(s,data())
        source=sum(stats[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes',
            'retained_regional_index_estimated_bytes'))
    with RustWorkerSession(worker,cache_limit_bytes=source+1) as s:
        before=prepare(s,data())
        response=s.dataset_regional_model_batch('region',[job(key=f'r{i}') for i in range(5)],workers=2)
        assert response['parallel']['threads_started']==0
        assert response['parallel']['max_active_workers']==0
        assert all(row['status']=='error' and row['error']['phase']=='selection' for row in response['jobs'])
        assert s.stats()==before
