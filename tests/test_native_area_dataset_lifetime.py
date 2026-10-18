"""Owned regional PBF sources survive only through native area publication."""
from pathlib import Path
import pytest
from riverfahrplan import area_file_rust, native_regional
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary, build, artifacts
from test_retained_area_index import threads


def sources(tmp_path,osmium):
    return [pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/name,osmium)
            for dataset,name in [(data(),'rivers.pbf'),(boundary(),'areas.pbf')]]


@pytest.mark.parametrize('batch',[0,2])
def test_owned_source_is_live_for_areas_and_closed_before_global_publication(batch,worker,osmium,tmp_path,monkeypatch):
    rivers,areas=sources(tmp_path,osmium)
    expected=build(data(),tmp_path/'expected',worker,retained=True,boundary_dataset=boundary(),native_model_batch_size=batch)
    assert expected['summary']['failed_rivers']==0
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();calls=[];operation=session.operation
        def record(packet,**kw):
            calls.append(packet)
            if packet['op']=='area_file_dataset':
                assert packet['dataset_key'].startswith('regional-')
                assert len(threads(session))==1
            if packet['op']=='call' and packet.get('mode')=='--manifest':
                assert not session.stats()['retained_datasets']
            return operation(packet,**kw)
        monkeypatch.setattr(session,'operation',record)
        actual=build(None,tmp_path/'actual',session,retained=True,native_region_pbf_paths=[rivers],
                     native_area_pbf_paths=[areas],osmium_command=osmium,structural_qa_backend='rust',native_model_batch_size=batch)
        assert actual['summary']['failed_rivers']==0
        assert sum(p['op']=='area_file_dataset' for p in calls)==2
        assert not any(p['op']=='call' and p.get('mode')=='--river-area-view' for p in calls)
        assert session.stats()==before and not threads(session)
    assert artifacts(tmp_path/'actual')==artifacts(tmp_path/'expected')


@pytest.mark.parametrize('failure',['query','ack'])
def test_failure_releases_both_indices_without_publishing_partial_file(failure,worker,osmium,tmp_path,monkeypatch):
    rivers,areas=sources(tmp_path,osmium);seen=[]
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();enrich=session.area_file_dataset
        def fail(key,dataset_key,request):
            source=Path(request['input_path']);seen.append((source,source.read_bytes()))
            if failure=='query':raise ValueError('dataset-area-failure')
            result=enrich(key,dataset_key,request);result['sha256']='0'*64;return result
        monkeypatch.setattr(session,'area_file_dataset',fail)
        with pytest.raises(ValueError):
            build(None,tmp_path/'actual',session,retained=True,native_region_pbf_paths=[rivers],
                  native_area_pbf_paths=[areas],osmium_command=osmium,structural_qa_backend='rust',native_model_batch_size=2)
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}
    assert len(seen)==1 and seen[0][0].read_bytes()==seen[0][1]
    assert not list((tmp_path/'actual').rglob('.riverfahrplan-*'))
