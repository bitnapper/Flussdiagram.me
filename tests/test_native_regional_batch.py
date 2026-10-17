"""Serial batch parity, isolation, bounded retained state and export diagnostics."""
from copy import deepcopy
import json
import pytest

from riverfahrplan.graph_rust import _decode, assert_graph_equivalent
from riverfahrplan.native_model import _restore, native_model_result
from riverfahrplan.worker_session import RustWorkerSession, model_configuration
from riverfahrplan.native_batch import main
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data

STAGES = ('start','features','connections','transfers','side_networks','branches','finalize')


def prepare(session, dataset):
    session.import_dataset('region', dataset)
    session.dataset_regional_index('region')
    return session.stats()


def job(identity='QTEST', key='result'):
    return {'river_id':identity, 'save_as':key}


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('include_graph', [False, True])
def test_matches_staged_selected_model(name, filename, identity, old, include_graph, worker):
    dataset = reference.load_case(filename, old)
    original = deepcopy(dataset.to_overpass_json())
    with RustWorkerSession(worker) as s:
        before = prepare(s, dataset)
        s.dataset_regional_subset('region', identity, save_as='single')
        expected_graph, expected = native_model_result(None, identity, rust_command=s,
            retained_dataset_key='single', include_graph=include_graph)
        s.drop('single')
        batch = s.dataset_regional_model_batch('region', [job(identity)], include_graph=include_graph)
        assert batch['schema_version'] == 85 and batch['execution'] == 'serial'
        row, = batch['jobs']
        assert row['status'] == 'ok', row
        result = s.get('result')
        assert set(result) == ({'model','graph'} if include_graph else {'model'})
        assert _restore(result['model']).as_dict() == expected.as_dict()
        if include_graph:
            assert_graph_equivalent(expected_graph, _decode(result['graph']))
        assert set(row['phase_seconds']) == {'selection','result',*STAGES}
        assert all(t >= 0 for t in row['phase_seconds'].values())
        assert s.stats()['retained_datasets'] == 1
        s.drop('result')
        assert s.stats() == before
    assert dataset.to_overpass_json() == original


def test_order_and_error_between_successes(worker):
    with RustWorkerSession(worker) as s:
        before = prepare(s, data())
        batch = s.dataset_regional_model_batch('region', [job('QTEST','first'),
            job('QMISSING','bad'), job('QOTHER','other'), job('QTEST','last')])
        assert [r['river_id'] for r in batch['jobs']] == ['QTEST','QMISSING','QOTHER','QTEST']
        assert [r['status'] for r in batch['jobs']] == ['ok','error','ok','ok']
        assert batch['jobs'][1]['error']['message']
        assert s.get('first') == s.get('last')
        for key in ('first','other','last'):
            s.drop(key)
        assert s.stats() == before
        assert s.drop('bad')['dropped'] is False


@pytest.mark.parametrize('stage', STAGES)
def test_stage_failure_cleans_intermediate_state(stage, worker):
    with RustWorkerSession(worker) as s:
        before = prepare(s, data())
        operation = s.operation
        def broken(packet, **kwargs):
            packet['configuration'][stage]['schema_version'] = 0
            return operation(packet, **kwargs)
        s.operation = broken
        rows = s.dataset_regional_model_batch('region', [job(),job('QOTHER','other')])['jobs']
        assert [r['status'] for r in rows] == ['error','error']
        assert all(r['error']['phase'] == stage for r in rows)
        s.operation = operation
        assert s.stats() == before
        assert s.dataset_regional_model_batch('region',[job()])['jobs'][0]['status'] == 'ok'
        s.drop('result')
        assert s.stats() == before


@pytest.mark.parametrize('jobs', [
    [job(key='region')], [job(key='existing')], [job(),job()],
    [job(key='x'),job(key='x:dataset')], [job(key='')], [job(key='x'*241)],
    [job(identity='')], [job(identity='x'*257)], [job()]*1025,
])
def test_preflight_never_modifies_caller_objects(jobs, worker):
    with RustWorkerSession(worker) as s:
        prepare(s,data())
        s.put('existing', {'keep':True})
        before=s.stats()
        with pytest.raises(ValueError):
            s.dataset_regional_model_batch('region',jobs)
        assert s.stats() == before
        assert s.get('existing') == {'keep':True}


def test_empty_and_missing_index_and_bad_packet(worker):
    with RustWorkerSession(worker) as s:
        s.import_dataset('region',data())
        with pytest.raises(ValueError,match='prepared retained region'):
            s.dataset_regional_model_batch('region',[])
        s.dataset_regional_index('region')
        before=s.stats()
        assert s.dataset_regional_model_batch('region',[])['jobs']==[]
        for change in ('schema','missing_configuration','unknown_field'):
            packet={'op':'dataset_regional_model_batch','key':'region','schema_version':85,
                'jobs':[job()],'configuration':{stage:model_configuration(stage,river_id='') for stage in STAGES}}
            if change=='schema':packet['schema_version']=0
            elif change=='missing_configuration':del packet['configuration']['features']
            else:packet['configuration']['features']['surprise']=True
            with pytest.raises(ValueError):s.operation(packet)
            assert s.stats()==before


def test_retained_results_respect_budget_and_leave_source_usable(worker):
    # Measure the required stage high-water mark, then allow only a few results.
    with RustWorkerSession(worker) as s:
        prepare(s,data())
        s.dataset_regional_subset('region','QTEST',save_as='single')
        peak=0
        for stage in STAGES:
            if stage=='start':s.dataset_model_start('single','QTEST',save_as='model')
            else:getattr(s,'dataset_model_'+stage)('single','model',save_as='model')
            stats=s.stats()
            peak=max(peak,sum(stats[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes','retained_regional_index_estimated_bytes')))
        s.drop('model');s.drop('single')
        row=s.dataset_regional_model_batch('region',[job()])['jobs'][0]
        result_bytes=row['retained']['bytes']
    with RustWorkerSession(worker,cache_limit_bytes=peak+2*result_bytes) as s:
        before=prepare(s,data())
        rows=s.dataset_regional_model_batch('region',[job(key=f'job{i}') for i in range(20)])['jobs']
        assert rows[0]['status']=='ok'
        assert any(r['status']=='error' and 'limit exceeded' in r['error']['message'] for r in rows)
        assert s.stats()['retained_datasets']==1
        for row in rows:
            if row['status']=='ok':s.drop(row['retained']['key'])
        assert s.stats()==before
        assert s.dataset_regional_model_batch('region',[job()])['jobs'][0]['status']=='ok'
        s.drop('result')
        assert s.stats()==before


@pytest.mark.parametrize('include_graph',[False,True])
def test_pbf_cli_exports_report_and_continues_errors(include_graph,worker,osmium,tmp_path,capsys):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    output=tmp_path/'export'
    args=['--pbf-input',str(source),'--rust-command',worker,'--osmium-command',osmium,
        '--river-id','QTEST','--river-id','QMISSING','--river-id','QOTHER',
        '--river-id','QTEST','--batch-size','3','--output-dir',str(output)]
    if include_graph:args+=['--include-graph']
    assert main(args)==1
    report=json.loads((output/'batch-report.json').read_text())
    assert report['summary']=={'ok':3,'error':1}
    assert [r['status'] for r in report['jobs']]==['ok','error','ok','ok']
    assert set(report['retained_after_export'].values())=={0}
    assert (output/'0001-river.json').read_bytes()==(output/'0004-river.json').read_bytes()
    assert len(list(output.glob('*graph.json')))==(3 if include_graph else 0)
    assert not list(tmp_path.glob('.native-batch-*'))
    previous=(output/'batch-report.json').read_bytes()
    with pytest.raises(SystemExit):main(args)
    assert (output/'batch-report.json').read_bytes()==previous


@pytest.mark.parametrize('extra',[['--timeout','nan'],['--timeout','0'],['--batch-size','0'],['--batch-size','1025'],['--native-cache-mib','0']])
def test_cli_invalid_options_before_import(extra,worker,tmp_path):
    with pytest.raises(SystemExit):
        main(['--pbf-input','absent.pbf','--river-id','QTEST','--rust-command',worker,
            '--output-dir',str(tmp_path/'output'),*extra])
    assert not (tmp_path/'output').exists()


def test_one_request_and_link_configuration_matches_native_entry(worker,monkeypatch):
    from riverfahrplan import hydrology, graph
    with RustWorkerSession(worker) as s:
        before=prepare(s,data())
        links={wid:'QOTHER' for wid in data().ways}
        s.dataset_regional_subset('region','QTEST',save_as='single')
        _, expected=native_model_result(None,'QTEST',rust_command=s,
            retained_dataset_key='single',way_river_ids=links,include_graph=False)
        s.drop('single')
        def forbidden(*args,**kwargs):raise AssertionError('Python algorithm or staged RPC executed')
        monkeypatch.setattr(hydrology,'build_river_model',forbidden)
        monkeypatch.setattr(graph,'build_graph',forbidden)
        for stage in STAGES:monkeypatch.setattr(s,'dataset_model_'+stage,forbidden)
        packets=[]
        original=s.operation
        def operation(packet,**kwargs):
            packets.append(packet)
            return original(packet,**kwargs)
        s.operation=operation
        rows=s.dataset_regional_model_batch('region',[job(),job(key='again')],way_river_ids=links)['jobs']
        assert len(packets)==1 and packets[0]['op']=='dataset_regional_model_batch'
        assert packets[0]['configuration']['connections']['way_river_ids']==[]
        assert rows[0]['status']==rows[1]['status']=='ok'
        assert _restore(s.get('result')['model']).as_dict()==expected.as_dict()
        s.drop('result');s.drop('again')
        assert s.stats()==before


def test_cli_infrastructure_error_publishes_no_partial_output(worker,tmp_path,monkeypatch):
    def fail(*args,**kwargs):raise ValueError('source import failed')
    monkeypatch.setattr(RustWorkerSession,'import_pbf',fail)
    with pytest.raises(ValueError,match='source import failed'):
        main(['--pbf-input','absent.pbf','--river-id','QTEST','--rust-command',worker,
              '--output-dir',str(tmp_path/'output')])
    assert not (tmp_path/'output').exists()
    assert not list(tmp_path.glob('.native-batch-*'))


def test_batch_timeout_terminates_worker_without_retry(worker,monkeypatch):
    import queue
    with RustWorkerSession(worker) as s:
        prepare(s,data())
        def timeout(*args,**kwargs):raise queue.Empty
        monkeypatch.setattr(s._responses,'get',timeout)
        with pytest.raises(ValueError,match='timed out'):
            s.dataset_regional_model_batch('region',[job()])
        assert s.process.poll() is not None
        with pytest.raises(ValueError,match='closed'):
            s.dataset_regional_model_batch('region',[job()])
