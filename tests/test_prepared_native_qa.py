"""QA is computed on the owned subset before native batch cleanup."""
from copy import deepcopy
import json
import pytest

from riverfahrplan import regional_model_batch
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.model_qa_rust import collect
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts


@pytest.mark.parametrize('workers',[1,2])
@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_native_prepared_findings_match_the_legacy_adapter(workers,name,filename,identity,old,worker):
    source=reference.load_case(filename,old)
    with RustWorkerSession(worker) as session:
        index=RetainedRegionalIndex(source,session)
        try:
            subset=index.subset_for(identity)
            response=session.dataset_regional_model_batch(index.key,
                [{'river_id':identity,'save_as':'model'}],include_graph=True,workers=workers,prepare_qa=True)
            assert response['schema_version']==118
            row=response['jobs'][0];assert row['status']=='ok'
            state=session.get('model')
            assert set(state)=={'graph','model'}
            # Export-normalized records are the production native-PBF contract.
            exported=index.export_records(index._last_selection[1])
            from riverfahrplan.native_model import read_retained_native_publication
            graph,model=read_retained_native_publication(session,'model',identity)
            expected=collect(exported,graph,model,backend='rust',rust_command=session,
                reference=lambda:None,retained_model_key='model')
            actual=collect(exported,graph,model,backend='compare',rust_command=session,
                reference=lambda:expected,retained_model_key='model',prepared_qa=deepcopy(row['qa']))
            assert actual==expected
            assert row['phase_seconds']['qa']>=0
            session.drop('model')
        finally:index.close()
        assert session.stats()['retained_values']==0


def test_prepared_qa_reports_missing_spring_role(worker):
    dataset = reference.load_case('simple_river.json')
    dataset.nodes[3].tags['natural'] = 'spring'
    with RustWorkerSession(worker) as session:
        index = RetainedRegionalIndex(dataset, session)
        try:
            response = session.dataset_regional_model_batch(
                index.key, [{'river_id': 'QTEST', 'save_as': 'model'}],
                include_graph=True, prepare_qa=True)
            row, = response['jobs']
            assert row['status'] == 'ok', row
            findings = [finding for finding in row['qa']['findings']
                        if finding['code'] == 'missing_spring_relation_members']
            finding, = findings
            assert finding['details'] == {'spring_node_ids': [3]}
            session.drop('model')
        finally:
            index.close()


@pytest.mark.parametrize('workers',[1,2])
def test_publication_bytes_and_no_second_qa_request(workers,worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    options=dict(structural_qa_backend='rust',native_region_pbf_paths=[path],osmium_command=osmium,
        boundary_dataset=boundary(),native_model_batch_size=2,native_model_workers=workers,standalone_svg=True)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        with monkeypatch.context() as patch:
            patch.setattr(regional_model_batch,'_PREPARE_NATIVE_QA',False)
            old=build(None,tmp_path/'old',session,retained=True,**options)
        def forbidden(*args,**kwargs):raise AssertionError('full QA dataset was sent again')
        monkeypatch.setattr(session,'model_qa',forbidden)
        new=build(None,tmp_path/'new',session,retained=True,**options)
        assert new['summary']==old['summary'] and new['qa']==old['qa']
        assert artifacts(tmp_path/'new')==artifacts(tmp_path/'old')
        states=lambda folder:{p.parent.name:json.loads(p.read_text()) for p in folder.rglob('.render-state.json')}
        assert states(tmp_path/'new')==states(tmp_path/'old')
        assert session.stats()==before
        warm=build(None,tmp_path/'new',session,retained=True,incremental=True,**options)
        assert warm['summary']['reused_rivers']==2
        assert session.stats()==before


@pytest.mark.parametrize('workers',[1,2])
def test_missing_graph_rejected_without_changing_caller_state(workers,worker):
    with RustWorkerSession(worker) as session:
        index=RetainedRegionalIndex(data(),session)
        try:
            before=session.stats()
            with pytest.raises(ValueError):
                session.dataset_regional_model_batch(index.key,[{'river_id':'QTEST','save_as':'m'}],
                    prepare_qa=True,workers=workers)
            assert session.stats()==before
        finally:index.close()


def test_bad_first_qa_releases_every_result_and_can_retry(worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    options=dict(structural_qa_backend='rust',native_region_pbf_paths=[path],osmium_command=osmium,
        boundary_dataset=boundary(),native_model_batch_size=2,native_model_workers=2)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        original=session.dataset_regional_model_batch
        def invalid(*args,**kwargs):
            value=original(*args,**kwargs)
            value['jobs'][0]['qa']={'schema_version':1,'findings':[{}]}
            return value
        with monkeypatch.context() as patch:
            patch.setattr(session,'dataset_regional_model_batch',invalid)
            result=build(None,tmp_path/'bad',session,retained=True,**options)
        assert result['summary']['failed_rivers']==1
        assert session.stats()==before and session.get('caller')=={'keep':True}
        result=build(None,tmp_path/'retry',session,retained=True,**options)
        assert result['summary']['failed_rivers']==0
        assert session.stats()==before
