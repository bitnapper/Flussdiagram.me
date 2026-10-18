"""Prepare one budgeted area index before regional/model memory grows."""
import gzip
import json
import pytest
from riverfahrplan import regional, native_regional
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary, build, artifacts
from test_retained_area_index import threads


def source(tmp_path,osmium):
    return pbf_fixtures.make_pbf(boundary().to_overpass_json(),tmp_path/'boundaries.pbf',osmium)


def test_prepared_index_precedes_region_and_parallel_models(worker,osmium,tmp_path,monkeypatch):
    path=source(tmp_path,osmium)
    expected=build(data(),tmp_path/'expected',worker,retained=True,boundary_dataset=boundary())
    assert expected['summary']['failed_rivers']==0
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();operations=[];operation=session.operation
        def measured(packet,**kw):
            operations.append(packet['op'])
            if packet['op'] in {'import_dataset','dataset_regional_model_batch'}:
                held=session.stats()
                assert held['retained_area_indices']==1 and held['retained_area_index_estimated_bytes']>0
                assert len(threads(session))==1
            return operation(packet,**kw)
        # stats calls must bypass this recorder to avoid recursion.
        monkeypatch.setattr(session,'operation',measured)
        actual=build(data(),tmp_path/'actual',session,retained=True,native_area_pbf_paths=[path],
                     osmium_command=osmium,native_model_batch_size=2,native_model_workers=2)
        assert actual['summary']['failed_rivers']==0
        assert operations.count('area_index_pbf')==1
        assert operations.index('area_index_pbf')<operations.index('import_dataset')<operations.index('dataset_regional_model_batch')
        assert operations.count('area_index')==0
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}
    assert artifacts(tmp_path/'actual')==artifacts(tmp_path/'expected')
    metrics=json.loads(gzip.decompress((tmp_path/'actual/build-metrics-details.json.gz').read_bytes()))
    assert 0<=metrics['native_area_preparation_seconds']<=metrics['total_run_seconds']
    assert metrics['native_model_max_active_workers']==2


@pytest.mark.parametrize('phase',['region','catalogue','areas'])
def test_prepared_index_cleanup_on_downstream_failure(phase,worker,osmium,tmp_path,monkeypatch):
    path=source(tmp_path,osmium)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        def fail(*a,**kw):
            assert session.stats()['retained_area_indices']==1 and len(threads(session))==1
            raise RuntimeError('downstream-'+phase)
        if phase=='region':monkeypatch.setattr(session,'import_dataset',fail)
        elif phase=='catalogue':monkeypatch.setattr(regional,'build_catalogue',fail)
        else:
            import riverfahrplan.area_file_rust as area_file
            monkeypatch.setattr(area_file,'enrich_area_file',fail)
        with pytest.raises(RuntimeError,match='downstream-'+phase):
            build(data(),tmp_path/'out',session,retained=True,native_area_pbf_paths=[path],osmium_command=osmium)
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}


def test_failed_preparation_never_starts_region(worker,osmium,tmp_path,monkeypatch):
    path=source(tmp_path,osmium)
    def forbidden(*a,**kw):raise AssertionError('region must not start after failed area admission')
    monkeypatch.setattr(native_regional,'RetainedRegionalIndex',forbidden)
    with RustWorkerSession(worker,cache_limit_bytes=1024**2) as session:
        before=session.stats()
        with pytest.raises(ValueError,match='byte estimate limit'):
            build(data(),tmp_path/'out',session,retained=True,native_area_pbf_paths=[path],osmium_command=osmium)
        assert session.stats()==before and not threads(session)


def test_preparation_is_an_exposed_phase():
    assert regional._slowest_phase({'native_area_preparation_seconds':5,'areas_seconds':1})=={
        'key':'native_area_preparation_seconds','name':'Gebietsindex vorbereiten','seconds':5}
