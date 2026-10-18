"""Resolve file paths from a retained source, without Python views/coordinates."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from riverfahrplan import area_file_rust
from riverfahrplan.areas import AreaIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from test_area_file_rust import model
from test_area_file_enrichment import encoded
from test_retained_area_index import threads


class ForbiddenNodes:
    def __contains__(self, key): raise AssertionError('Python coordinate lookup')
    def __getitem__(self, key): raise AssertionError('Python coordinate lookup')


def import_nodes(session, dataset):
    session.import_dataset('source', OsmDataset(nodes=deepcopy(dataset.nodes)))


@pytest.mark.parametrize('case', CASES)
def test_file_and_source_are_native_owned(case, worker, tmp_path, monkeypatch):
    dataset=data(case); source=model(); source['main_path']=[1,7,3]
    path=tmp_path/'river.json'; path.write_text(json.dumps(source))
    expected=encoded(source,AreaIndex(dataset),dataset.nodes)
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset); before=session.stats()
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            calls=[]; operation=session.operation
            def record(packet,**kw):calls.append(deepcopy(packet));return operation(packet,**kw)
            monkeypatch.setattr(session,'operation',record)
            def forbidden(*a,**kw):raise AssertionError('Python file view')
            monkeypatch.setattr(area_file_rust,'_run',forbidden)
            text,binary=Path.read_text,Path.read_bytes
            def guarded_text(self,*a,**kw):
                if self.name=='river.json':raise AssertionError('whole Python file read')
                return text(self,*a,**kw)
            def guarded_binary(self,*a,**kw):
                if self.name=='river.json':raise AssertionError('whole Python file read')
                return binary(self,*a,**kw)
            monkeypatch.setattr(Path,'read_text',guarded_text);monkeypatch.setattr(Path,'read_bytes',guarded_binary)
            area_file_rust.enrich_area_file(path,'Q1',index,ForbiddenNodes(),rust_command=session,native_dataset_key='source')
            assert len(calls)==1 and calls[0]['op']=='area_file_dataset'
            assert set(calls[0]['request'])=={'schema_version','river_id','input_path','output_path','input_limit_bytes'}
            assert calls[0]['schema_version']==calls[0]['request']['schema_version']==106
            assert len(threads(session))==1
        assert session.stats()==before and not threads(session)
        session.drop('source')
    with path.open('rb') as stream:assert stream.read()==expected
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('path_ids', [[],[1],[1,2,3],[1,999,3],[1,2**1000,3]])
@pytest.mark.parametrize('identity', ['Q1','R2','W3'])
def test_native_missing_nodes_and_identities(path_ids,identity,worker,tmp_path):
    dataset=data('hole');source=model(identity);source['main_path']=path_ids
    path=tmp_path/'river.json';path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset)
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            area_file_rust.enrich_area_file(path,identity,index,ForbiddenNodes(),rust_command=session,native_dataset_key='source')
    assert path.read_bytes()==encoded(source,AreaIndex(dataset),dataset.nodes)


@pytest.mark.parametrize('count', [0,1023,1024,2048])
def test_native_file_chunks(count,worker,tmp_path):
    dataset=data('hole');source=model();source['branches']=[{'junction_lon':.5,'junction_lat':.5} for _ in range(count)]
    path=tmp_path/'river.json';path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset)
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            area_file_rust.enrich_area_file(path,'Q1',index,ForbiddenNodes(),rust_command=session,native_dataset_key='source')
    assert path.read_bytes()==encoded(source,AreaIndex(dataset),dataset.nodes)


@pytest.mark.parametrize('failure',['outer','inner','area_key','dataset_key','dropped','identity','limit','output_limit',
                                   'same_path','extra','missing_main','float_id','bool_id','branches','branch','late_point','metadata'])
def test_invalid_native_files_preserve_caller_state(failure,worker,tmp_path):
    dataset=data('way');source=model();path=tmp_path/'river.json';output=tmp_path/'staged.json';output.write_bytes(b'keep')
    if failure=='missing_main':source.pop('main_path')
    elif failure=='float_id':source['main_path']=[1.0]
    elif failure=='bool_id':source['main_path']=[2**1000,True]
    elif failure=='branches':source['branches']=None
    elif failure=='branch':source['branches']=[None]
    elif failure=='late_point':source['branches']=[{} for _ in range(1024)]+[{'junction_lon':True}]
    elif failure=='metadata':source['metadata']=None
    path.write_text(json.dumps(source));previous=path.read_bytes()
    request={'schema_version':106,'river_id':'Q1','input_path':str(path),'output_path':str(output),'input_limit_bytes':len(previous)+10}
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset);session.put('caller',{'keep':True})
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            packet={'op':'area_file_dataset','schema_version':106,'key':index._key,'dataset_key':'source','request':request}
            if failure=='outer':packet['schema_version']=105
            elif failure=='inner':request['schema_version']=105
            elif failure=='area_key':packet['key']='source'
            elif failure=='dataset_key':packet['dataset_key']='caller'
            elif failure=='dropped':session.drop('source')
            elif failure=='identity':request['river_id']='Q2'
            elif failure=='limit':request['input_limit_bytes']=2
            elif failure=='same_path':request['output_path']=str(path)
            elif failure=='extra':request['main_coordinates']=[]
            before=session.stats()
            with pytest.raises(ValueError):session.operation(packet)
            assert session.stats()==before and session.get('caller')=={'keep':True} and len(threads(session))==1
            assert index.containing_point(.5,.5)
    assert path.read_bytes()==previous and output.read_bytes()==b'keep'


@pytest.mark.parametrize('failure',['schema','bool','extra','identity','path','length','bytes_bool','hash','content','missing'])
def test_invalid_ack_is_atomic(failure,worker,tmp_path,monkeypatch):
    dataset=data('hole');path=tmp_path/'river.json';path.write_text(json.dumps(model()));previous=path.read_bytes()
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset)
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            enrich=session.area_file_dataset;before=session.stats()
            def corrupt(key,dataset_key,request):
                value=enrich(key,dataset_key,request);staged=Path(request['output_path'])
                if failure=='schema':value['schema_version']=105
                elif failure=='bool':value['schema_version']=True
                elif failure=='extra':value['extra']=None
                elif failure=='identity':value['river_id']='Q2'
                elif failure=='path':value['output_path']=str(path)
                elif failure=='length':value['bytes']+=1
                elif failure=='bytes_bool':value['bytes']=True
                elif failure=='hash':value['sha256']='0'*64
                elif failure=='content':staged.write_bytes(b'wrong')
                elif failure=='missing':staged.unlink()
                return value
            monkeypatch.setattr(session,'area_file_dataset',corrupt)
            with pytest.raises(ValueError):area_file_rust.enrich_area_file(path,'Q1',index,ForbiddenNodes(),rust_command=session,native_dataset_key='source')
            assert session.stats()==before and index.containing_point(.5,.5)
    assert path.read_bytes()==previous and not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('variant',['compare','mixed','mutation','no_key'])
def test_explicit_adapters_preserve_existing_checks(variant,worker,tmp_path,monkeypatch):
    dataset=data('way');source=model();path=tmp_path/'river.json';path.write_text(json.dumps(source))
    backend='compare' if variant in {'compare','mixed'} else 'rust'
    with RustWorkerSession(worker) as session:
        import_nodes(session,dataset)
        with AreaIndex(dataset,backend=backend,rust_command=session) as index:
            if variant=='mutation':index.areas[0]['name']='changed'
            expected=encoded(source,index,dataset.nodes)
            def forbidden(*a,**kw):raise AssertionError('explicit adapter bypassed')
            monkeypatch.setattr(session,'area_file_dataset',forbidden)
            area_file_rust.enrich_area_file(path,'Q1',index,dataset.nodes,
                backend='compare' if variant=='compare' else 'rust',rust_command=session,
                native_dataset_key=None if variant=='no_key' else 'source')
    assert path.read_bytes()==expected
