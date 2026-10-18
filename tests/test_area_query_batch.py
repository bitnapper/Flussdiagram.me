"""Bounded held-area query batches preserve order and atomic publication."""
from copy import deepcopy
import json
import pytest
from riverfahrplan.areas import AreaIndex
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan import area_file_rust
from test_areas_rust import worker, data, CASES
from test_retained_area_index import threads
from test_area_file_rust import model

POINTS=[(.5,.5),(0,.5),(1,1),(.7,1),(2,2),(3,3),(None,1)]

@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_batch_matches_python_and_individual_queries(case,backend,worker,monkeypatch):
    dataset=data(case);reference=AreaIndex(dataset)
    expected={'traversed_areas':reference.intersect([1,7,3],dataset.nodes),
              'junction_areas':[reference.containing_point(*p) for p in POINTS]}
    with RustWorkerSession(worker) as session:
        before=session.stats();calls=[];operation=session.operation
        def record(packet,**kw):calls.append(deepcopy(packet));return operation(packet,**kw)
        monkeypatch.setattr(session,'operation',record)
        with AreaIndex(dataset,backend=backend,rust_command=session) as index:
            assert index.intersect_and_points([1,7,3],dataset.nodes,iter(POINTS))==expected
            assert len([p for p in calls if p['op']=='area_query_batch'])==1
            assert not any(p['op']=='area_query' for p in calls)
            assert len(threads(session))==1
            assert index.intersect([1,7,3],dataset.nodes)==expected['traversed_areas']
            assert [index.containing_point(*p) for p in POINTS]==expected['junction_areas']
        assert session.stats()==before and not threads(session)

@pytest.mark.parametrize('count',[0,1,1023,1024,2048])
def test_batch_split_boundaries_preserve_every_query(count,worker,monkeypatch):
    dataset=data('hole');reference=AreaIndex(dataset);points=[POINTS[i%len(POINTS)] for i in range(count)]
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            calls=[];batch=session.area_query_batch
            def record(key,queries):calls.append(len(queries));return batch(key,queries)
            monkeypatch.setattr(session,'area_query_batch',record)
            assert index.intersect_and_points([999],{},points)=={
                'traversed_areas':[], 'junction_areas':[reference.containing_point(*p) for p in points]}
            assert calls==[min(1024,1+count-offset) for offset in range(0,1+count,1024)]

@pytest.mark.parametrize('backend',['rust','compare'])
def test_batch_preserves_public_identity_field_order_and_mutations(backend,worker):
    dataset=data('sort')
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend=backend,rust_command=session) as index:
            index.areas[-1]['name']='changed'
            expected={'traversed_areas':index.intersect([1,7,3],dataset.nodes),
                      'junction_areas':[index.containing_point(0,.5)]}
            result=index.intersect_and_points([1,7,3],dataset.nodes,[(0,.5)])
            assert json.dumps(result,ensure_ascii=False)==json.dumps(expected,ensure_ascii=False)
            assert result['traversed_areas']
            assert all(a is index._records[a['object_type'],a['osm_id']] for a in result['traversed_areas'])
            assert all(list(a)[-1]=='match' for a in result['junction_areas'][0])

@pytest.mark.parametrize('failure',['outer','inner','query_schema','query_extra','extra','mode','index','coordinates','oversize','foreign'])
def test_batch_errors_do_not_change_index_or_caller_state(failure,worker):
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True})
        with AreaIndex(data('hole'),backend='rust',rust_command=session) as index:
            q={'schema_version':102,'mode':'point','coordinates':[[.5,.5]]}
            request={'schema_version':104,'queries':[deepcopy(q),q]}
            packet={'op':'area_query_batch','schema_version':104,'key':index._key,'request':request}
            if failure=='outer':packet['schema_version']=102
            elif failure=='inner':request['schema_version']=102
            elif failure=='query_schema':q['schema_version']=104
            elif failure=='query_extra':q['nodes']=[]
            elif failure=='extra':request['extra']=True
            elif failure=='mode':q['mode']='invalid'
            elif failure=='index':q['mode']='index';q['coordinates']=[]
            elif failure=='coordinates':q['coordinates']=[[0.,0.],[1.,1.]]
            elif failure=='oversize':request['queries']=[q]*1025
            elif failure=='foreign':packet['key']='caller'
            before=session.stats()
            with pytest.raises(ValueError):session.operation(packet)
            assert session.stats()==before and len(threads(session))==1
            assert index.containing_point(.5,.5) and session.get('caller')=={'keep':True}


def test_empty_native_batch_is_read_only(worker):
    with RustWorkerSession(worker) as session:
        with AreaIndex(data('way'),backend='rust',rust_command=session) as index:
            before=session.stats()
            assert session.area_query_batch(index._key,[])=={'schema_version':104,'key':index._key,'results':[]}
            assert session.stats()==before

@pytest.mark.parametrize('failure',['schema','bool','key','extra','type','count','inner_schema','identity','metadata','match','swap'])
def test_corrupt_batch_response_preserves_original_file(failure,worker,tmp_path,monkeypatch):
    path=tmp_path/'river.json';path.write_text(json.dumps(model()));previous=path.read_bytes();dataset=data('hole')
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            monkeypatch.setattr(index,'can_enrich_file',lambda command:False)
            before=session.stats();batch=session.area_query_batch
            def corrupt(*a,**kw):
                value=batch(*a,**kw)
                if failure=='schema':value['schema_version']=102
                elif failure=='bool':value['schema_version']=True
                elif failure=='key':value['key']='foreign'
                elif failure=='extra':value['extra']=True
                elif failure=='type':value['results']={}
                elif failure=='count':value['results'].pop()
                elif failure=='inner_schema':value['results'][0]['schema_version']=2
                elif failure=='identity':value['results'][1]['areas'][0]['osm_id']=999999
                elif failure=='metadata':value['results'][1]['areas'][0]['name']='changed'
                elif failure=='match':value['results'][1]['areas'][0]['match']='invalid'
                elif failure=='swap':value['results'][0],value['results'][1]=value['results'][1],value['results'][0]
                return value
            monkeypatch.setattr(session,'area_query_batch',corrupt)
            with pytest.raises(ValueError):area_file_rust.enrich_area_file(path,'Q1',index,dataset.nodes,rust_command=session)
            assert path.read_bytes()==previous and not list(tmp_path.glob('.riverfahrplan-*'))
            assert session.stats()==before and index.containing_point(.5,.5)


def test_second_chunk_failure_does_not_publish_partial_result(worker,tmp_path,monkeypatch):
    source=model();source['branches']=[{'junction_lon':.5,'junction_lat':.5} for _ in range(1024)]
    path=tmp_path/'river.json';path.write_text(json.dumps(source));previous=path.read_bytes();dataset=data('hole')
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            monkeypatch.setattr(index,'can_enrich_file',lambda command:False)
            batch=session.area_query_batch;calls=[];before=session.stats()
            def fail(key,queries):
                calls.append(len(queries))
                if len(calls)==2:raise ValueError('second batch failed')
                return batch(key,queries)
            monkeypatch.setattr(session,'area_query_batch',fail)
            with pytest.raises(ValueError,match='second batch failed'):
                area_file_rust.enrich_area_file(path,'Q1',index,dataset.nodes,rust_command=session)
            assert calls==[1024,1] and session.stats()==before
            assert path.read_bytes()==previous and not list(tmp_path.glob('.riverfahrplan-*'))
            assert index.containing_point(.5,.5)

@pytest.mark.parametrize('backend',['rust','compare'])
def test_free_adapter_keeps_legacy_queries(backend,worker):
    dataset=data('hole');reference=AreaIndex(dataset);index=AreaIndex(dataset,backend=backend,rust_command=worker)
    assert index.intersect_and_points([1,2],dataset.nodes,POINTS)=={
        'traversed_areas':reference.intersect([1,2],dataset.nodes),
        'junction_areas':[reference.containing_point(*p) for p in POINTS]}


def test_closed_index_rejects_batch(worker):
    with RustWorkerSession(worker) as session:
        index=AreaIndex(data('way'),backend='rust',rust_command=session);index.close()
        with pytest.raises(ValueError,match='closed'):index.intersect_and_points([],{},[])
