"""Batch model integration keeps publication, cache and source ownership intact."""
from copy import deepcopy
import json
from pathlib import Path
import pytest

from riverfahrplan import native_model, native_publication, pipeline, regional
from riverfahrplan.build_cache import STATE_FILE
from native_model_reference import read_retained_native_model
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary, build


def public_files(root):
    return {str(path.relative_to(root)):path.read_bytes() for path in root.rglob('*')
        if path.is_file() and path.name not in {STATE_FILE,'build-report.json','build-metrics.json',
                                                'build-metrics-details.json.gz'}}


def semantic(report):
    return {key:value for key,value in report.items() if key not in {'slowest_phase'}}


@pytest.mark.parametrize('size',[1,2,8])
@pytest.mark.parametrize('source',['dataset','pbf','native_preparation'])
def test_complete_publication_parity_and_no_model_recompute(size,source,worker,osmium,tmp_path,monkeypatch):
    original=data(); before_data=deepcopy(original.to_overpass_json())
    options={'boundary_dataset':boundary(),'standalone_svg':True}
    actual_data=original
    if source!='dataset':
        pbf=pbf_fixtures.make_pbf(original.to_overpass_json(),tmp_path/'input.pbf',osmium)
        options.update(native_region_pbf_paths=[pbf],osmium_command=osmium)
        if source=='native_preparation':
            actual_data=None
            options['structural_qa_backend']='rust'
    baseline=build(actual_data,tmp_path/'before',worker,retained=True,**options)
    def forbidden(*args,**kwargs):raise AssertionError('Per-river model recomputation executed')
    def forbidden_transfer(*args, **kwargs):
        raise AssertionError('Batch publication restored a full Python model')
    monkeypatch.setattr(native_model, '_restore', forbidden_transfer)
    monkeypatch.setattr(pipeline, 'process', forbidden_transfer)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        calls=[];batch=session.dataset_regional_model_batch
        def call(key,jobs,**kwargs):
            calls.append([j['river_id'] for j in jobs]);return batch(key,jobs,**kwargs)
        monkeypatch.setattr(session,'dataset_regional_model_batch',call)
        monkeypatch.setattr(RetainedRegionalIndex,'retain_river',forbidden)
        for stage in ('start','features','connections','transfers','side_networks','branches','finalize'):
            monkeypatch.setattr(session,'dataset_model_'+stage,forbidden)
        actual=build(actual_data,tmp_path/'after',session,retained=True,native_model_batch_size=size,**options)
        assert session.stats()==before
        assert session.get('caller')=={'keep':True}
    assert calls==([['QOTHER'],['QTEST']] if size==1 else [['QOTHER','QTEST']])
    assert semantic(actual)==semantic(baseline)
    assert public_files(tmp_path/'before')==public_files(tmp_path/'after')
    assert original.to_overpass_json()==before_data
    metrics=json.loads((tmp_path/'after/build-metrics.json').read_text())
    details=json.loads(__import__('gzip').decompress((tmp_path/'after/build-metrics-details.json.gz').read_bytes()))
    assert metrics['native_model_batch_size']==size
    assert metrics['native_model_batch_requests']==len(calls)
    assert all('native_model_batch' in row for row in details['rivers'])
    assert all('native_model_decode_seconds' in row['phase_seconds'] for row in details['rivers'])
    assert all('_native_model_batch' not in row for row in actual['rivers'])


def test_incremental_switch_reuses_and_mixed_cache_only_submits_miss(worker,tmp_path,monkeypatch):
    output=tmp_path/'site'
    def run(size):return build(data(),output,worker,retained=True,incremental=True,native_model_batch_size=size)
    assert run(0)['summary']['reused_rivers']==0
    def forbidden(*args,**kwargs):raise AssertionError('Cached model recomputed')
    with monkeypatch.context() as patch:
        patch.setattr(RustWorkerSession,'dataset_regional_model_batch',forbidden)
        assert run(8)['summary']['reused_rivers']==2
    assert json.loads((output/'build-metrics.json').read_text())['native_model_batch_requests']==0
    (output/'rivers/QTEST'/STATE_FILE).unlink()
    calls=[];method=RustWorkerSession.dataset_regional_model_batch
    def batch(self,key,jobs,**kwargs):
        calls.append([j['river_id'] for j in jobs]);return method(self,key,jobs,**kwargs)
    monkeypatch.setattr(RustWorkerSession,'dataset_regional_model_batch',batch)
    assert run(8)['summary']['reused_rivers']==1
    assert calls==[['QTEST']]
    assert run(0)['summary']['reused_rivers']==2


def test_missing_river_preserves_error_and_later_publication(worker,tmp_path):
    def run(path,size):
        return regional.build_regional_site(data(),path,__import__('riverfahrplan.resources',fromlist=['default_web_dir']).default_web_dir(),
            wikidata_ids=['QTEST','QMISSING','QOTHER'],jobs=1,model_backend='native',rust_command=worker,
            regional_backend='native',native_model_batch_size=size)
    expected=run(tmp_path/'before',0);actual=run(tmp_path/'after',3)
    assert semantic(actual)==semantic(expected)
    assert actual['summary']['failed_rivers']==1
    assert actual['summary']['rendered_rivers']==2
    assert public_files(tmp_path/'before')==public_files(tmp_path/'after')


@pytest.mark.parametrize('failure',['request','render','record','postprocess'])
def test_failure_cleanup_does_not_drop_caller_handles(failure,worker,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        def fail(*args,**kwargs):raise ValueError('deliberate '+failure)
        if failure=='request':monkeypatch.setattr(session,'dataset_regional_model_batch',fail)
        elif failure=='render':monkeypatch.setattr(native_publication,'process_held',fail)
        elif failure=='record':
            # An ordered record hook failure must unwind all already completed models.
            def progress(message):
                if message.startswith('  Fehler:') or message.startswith('  Fertig:'):
                    fail()
            monkeypatch.setattr(regional,'_render_river_case',lambda *args,**kwargs: (
                {'wikidata_id':args[0],'name':args[0],'status':'ok'},[],0,None,{}))
        else:monkeypatch.setattr(regional,'write_manifest',fail)
        if failure in {'postprocess','record'}:
            with pytest.raises(ValueError,match='deliberate '+failure):
                build(data(),tmp_path/'site',session,retained=True,native_model_batch_size=2,
                      **({'progress':progress} if failure=='record' else {}))
        else:
            report=build(data(),tmp_path/'site',session,retained=True,native_model_batch_size=2)
            assert report['summary']['failed_rivers']==2
        assert session.stats()==before
        assert session.get('caller')=={'keep':True}


@pytest.mark.parametrize('size',[-1,1025,True,1.5])
def test_invalid_sizes_before_region_import(size,tmp_path,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Region imported before validation')
    monkeypatch.setattr(RustWorkerSession,'import_dataset',forbidden)
    with pytest.raises(ValueError,match='native_model_batch_size'):
        build(data(),tmp_path/'site','/absent',retained=True,native_model_batch_size=size)
    assert not (tmp_path/'site').exists()


@pytest.mark.parametrize('backend,jobs',[('python',1),('native',2),('native','auto')])
def test_incompatible_modes_before_region_import(backend,jobs,tmp_path,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Region imported before validation')
    monkeypatch.setattr(RustWorkerSession,'import_dataset',forbidden)
    with pytest.raises(ValueError,match='native_model_batch_size'):
        regional.build_regional_site(data(),tmp_path/'site',Path('.'),rust_command='/absent',
            model_backend='native',regional_backend=backend,jobs=jobs,native_model_batch_size=2)


def test_retained_reader_ownership_and_identity_guards(worker):
    with pytest.raises(ValueError,match='caller-owned'):
        read_retained_native_model(worker,'key','QTEST')
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',data());session.dataset_regional_index('region')
        session.dataset_regional_model_batch('region',[{'river_id':'QTEST','save_as':'model'}],include_graph=True)
        before=session.stats()
        with pytest.raises(ValueError,match='different river'):
            read_retained_native_model(session,'model','QOTHER')
        assert session.stats()==before
        assert read_retained_native_model(session,'model','QTEST')[1].wikidata_id=='QTEST'
        session.put('wrong',{'model':{}})
        with pytest.raises(ValueError,match='graph and model'):
            read_retained_native_model(session,'wrong','QTEST')


def test_outer_render_failure_continues_and_releases_models(worker,tmp_path,monkeypatch):
    original=regional._render_river_case
    def render(identity,*args,**kwargs):
        if identity=='QOTHER':raise OSError('case directory unavailable')
        return original(identity,*args,**kwargs)
    monkeypatch.setattr(regional,'_render_river_case',render)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        report=build(data(),tmp_path/'site',session,retained=True,native_model_batch_size=2)
        assert report['summary']['failed_rivers']==1
        assert report['summary']['rendered_rivers']==1
        assert report['rivers'][0]['error_type']=='OSError'
        assert session.stats()==before


def test_deferred_river_never_enters_model_batch(worker,tmp_path,monkeypatch):
    from riverfahrplan.build_deferrals import DEFERRALS
    monkeypatch.setitem(DEFERRALS,'QOTHER',{'category':'incomplete_mapping','reason':'Test review'})
    calls=[];original=RustWorkerSession.dataset_regional_model_batch
    def batch(self,key,jobs,**kwargs):
        calls.append([j['river_id'] for j in jobs]);return original(self,key,jobs,**kwargs)
    monkeypatch.setattr(RustWorkerSession,'dataset_regional_model_batch',batch)
    report=build(data(),tmp_path/'site',worker,retained=True,native_model_batch_size=2)
    assert calls==[['QTEST']]
    assert report['rivers'][0]['status']=='deferred'
    assert report['summary']['rendered_rivers']==1


@pytest.mark.parametrize('flags',[
    ['--native-model-batch-size','-1'],
    ['--native-model-batch-size','1025'],
    ['--native-model-batch-size','2'],
    ['--native-model-batch-size','2','--model-backend','native','--regional-backend','native','--jobs','2'],
    ['--native-model-batch-size','2','--model-backend','native','--regional-backend','native','--jobs','auto'],
])
def test_cli_validation_before_pbf_read(flags,tmp_path,monkeypatch):
    import sys
    monkeypatch.setattr(sys,'argv',['riverfahrplan-regional-build','--build-engine','python','--pbf-input',str(tmp_path/'absent.pbf'),
        '--output',str(tmp_path/'site'),'--rust-command','/absent',*flags])
    with pytest.raises(SystemExit) as error:regional.main()
    assert error.value.code==2
    assert not (tmp_path/'site').exists()
