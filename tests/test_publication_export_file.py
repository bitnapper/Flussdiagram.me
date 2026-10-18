"""One bounded file bridge preserves selection, record order and cleanup."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan import publication_file_rust as adapter
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmDataset,OsmNode
from test_graph_rust import worker,osmium,pbf_fixtures
from test_connected_waterbodies_rust import data,CASES
from test_native_publication_files import file
from test_compact_python_region import export


def read(session,files,**kw):
    return adapter.read_publication_file(session,'region',files=files,
        river_way_ids=kw.pop('river_way_ids',[]),river_bounds=kw.pop('river_bounds',[]),
        preserve_tag_order=kw.pop('preserve_tag_order',False),**kw)


@pytest.mark.parametrize('case',[c for c in CASES if c!='nonfinite'])
def test_matches_legacy_selection_and_records(case,worker,tmp_path,monkeypatch):
    dataset,_=data(case);files=[file(tmp_path,'Q1',[1,2,4,999])]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats()
        selection=session.dataset_publication_files('region',files=files,river_way_ids=[10],river_bounds=[[-180,-90,180,90]])
        expected=export(session,selection).to_overpass_json();operations=[];operation=session.operation
        def record(packet,**kw):operations.append(deepcopy(packet));return operation(packet,**kw)
        monkeypatch.setattr(session,'operation',record)
        actual=read(session,files,river_way_ids=[10],river_bounds=[[-180,-90,180,90]])
        assert actual.to_overpass_json()==expected
        assert len(operations)==1 and operations[0]['op']=='dataset_publication_file'
        assert not {'node_ids','way_ids','relation_ids'} & operations[0]['request'].keys()
        assert session.stats()==before


@pytest.mark.parametrize('count',[0,1,4095,4096,4097,8193])
def test_chunk_boundaries_order_and_bounded_reads(count,worker,tmp_path,monkeypatch):
    dataset=OsmDataset(nodes={i:OsmNode(i,1.,2.,{}) for i in reversed(range(count))})
    files=[file(tmp_path,'W1',list(range(count)))]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);sizes=[];original=Path.open;acks=[];method=session.dataset_publication_file
        class Stream:
            def __init__(self,inner):self.inner=inner
            def __enter__(self):self.inner.__enter__();return self
            def __exit__(self,*a):return self.inner.__exit__(*a)
            def readline(self,size):sizes.append(size);assert 0<size<=session._response_limit+1;return self.inner.readline(size)
            def read(self,size):assert size==1;return self.inner.read(size)
        def guarded(self,*a,**kw):
            stream=original(self,*a,**kw)
            return Stream(stream) if self.name=='publication.jsonl' else stream
        def record(*a,**kw):result=method(*a,**kw);acks.append(result);return result
        monkeypatch.setattr(Path,'open',guarded);monkeypatch.setattr(session,'dataset_publication_file',record)
        actual=read(session,files)
        assert list(actual.nodes)==list(dataset.nodes) and actual.nodes==dataset.nodes
        assert acks[0]['chunks']==(count+4095)//4096 and len(sizes)==acks[0]['chunks']
        assert acks[0]['counts']=={'node_ids':count,'way_ids':0,'relation_ids':0}


def test_pbf_tag_order_matches_record_adapter(worker,osmium,tmp_path):
    dataset,_=data('base');dataset.nodes[1].tags={'z':'first','a':'last'}
    path=pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/'source.pbf',osmium)
    files=[file(tmp_path,'Q1',[1,2])]
    with RustWorkerSession(worker) as session:
        session.import_pbf('region',[path],osmium_command=osmium,preserve_tag_order=True)
        selection=session.dataset_publication_files('region',files=files)
        records=session.dataset_records('region',**selection,preserve_tag_order=True)
        expected=OsmDataset();adapter.merge_records(expected,records)
        actual=read(session,files,preserve_tag_order=True)
        assert actual.to_overpass_json()==expected.to_overpass_json()
        assert list(actual.nodes[1].tags)==list(expected.nodes[1].tags)


def test_late_native_error_removes_partial_export(worker,tmp_path):
    dataset,_=data('base');dataset.ways[10].tags['large']='x'*10000
    output=tmp_path/'partial.jsonl'
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats()
        packet={'op':'dataset_publication_file','schema_version':108,'key':'region','request':{
            'schema_version':108,'files':[],'river_way_ids':[10],'river_bounds':[],
            'input_limit_bytes':65536,'record_limit_bytes':2048,'output_path':str(output)}}
        with pytest.raises(ValueError,match='record byte limit'):session.operation(packet)
        assert session.stats()==before and not output.exists()


def test_second_block_failure_never_returns_partial_view(worker,tmp_path,monkeypatch):
    dataset=OsmDataset(nodes={i:OsmNode(i,1.,2.,{}) for i in range(4097)})
    files=[file(tmp_path,'Q1',list(dataset.nodes))]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats();method=session.dataset_publication_file;paths=[]
        def corrupt(*a,**kw):
            ack=method(*a,**kw);path=Path(ack['output_path']);paths.append(path)
            blocks=[json.loads(line) for line in path.read_bytes().splitlines()];blocks[1]['offset']=0
            raw=b''.join(json.dumps(b,separators=(',',':')).encode()+b'\n' for b in blocks)
            path.write_bytes(raw);ack['bytes']=len(raw);ack['sha256']=hashlib.sha256(raw).hexdigest();return ack
        monkeypatch.setattr(session,'dataset_publication_file',corrupt)
        with pytest.raises(ValueError,match='record block'):read(session,files)
        assert session.stats()==before
    assert paths and not paths[0].parent.exists()


@pytest.mark.parametrize('failure',['outer','inner','key','missing','identity','input_limit','record_limit','zero_limit',
                                    'extra','existing','parent','tag_order'])
def test_native_failures_preserve_source_and_existing_files(failure,worker,tmp_path):
    dataset,_=data('base');files=[file(tmp_path,'Q1',[1,2])];out=tmp_path/'output.jsonl'
    request={'schema_version':108,'files':files,'river_way_ids':[],'river_bounds':[],
             'input_limit_bytes':65536,'record_limit_bytes':65536,'output_path':str(out),'preserve_tag_order':False}
    packet={'op':'dataset_publication_file','key':'region','schema_version':108,'request':request}
    if failure=='outer':packet['schema_version']=107
    elif failure=='inner':request['schema_version']=107
    elif failure=='key':packet['key']='caller'
    elif failure=='missing':files[0]['input_path']=str(tmp_path/'missing')
    elif failure=='identity':files[0]['river_id']='Q2'
    elif failure=='input_limit':request['input_limit_bytes']=2
    elif failure=='record_limit':request['record_limit_bytes']=2
    elif failure=='zero_limit':request['record_limit_bytes']=0
    elif failure=='extra':request['extra']=None
    elif failure=='existing':out.write_bytes(b'keep')
    elif failure=='parent':request['output_path']=str(tmp_path/'missing'/'output.jsonl')
    elif failure=='tag_order':request['preserve_tag_order']=True
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError):session.operation(packet)
        assert session.stats()==before and session.get('caller')=={'keep':True}
        assert session.dataset_publication_select('region',extra_node_ids=[1])['node_ids']
    if failure=='existing':assert out.read_bytes()==b'keep'
    else:assert not out.exists()


@pytest.mark.parametrize('failure',['schema','bool','key','extra','path','bytes','bytes_bool','hash','counts','counts_bool',
                                    'chunks','missing','content','frame_schema','field','offset','offset_bool','records',
                                    'count','kind','identity','duplicate','tag_keys','newline','trailing'])
def test_corrupt_ack_or_file_is_rejected_and_removed(failure,worker,tmp_path,monkeypatch):
    dataset,_=data('base');files=[file(tmp_path,'Q1',[1,2])];directories=[];temporary=adapter.TemporaryDirectory
    def directory(**kw):
        value=temporary(dir=tmp_path,**kw);directories.append(Path(value.name));return value
    monkeypatch.setattr(adapter,'TemporaryDirectory',directory)
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats();method=session.dataset_publication_file
        def corrupt(*a,**kw):
            ack=method(*a,**kw);path=Path(ack['output_path'])
            if failure=='schema':ack['schema_version']=107
            elif failure=='bool':ack['schema_version']=True
            elif failure=='key':ack['key']='caller'
            elif failure=='extra':ack['extra']=None
            elif failure=='path':ack['output_path']='wrong'
            elif failure=='bytes':ack['bytes']+=1
            elif failure=='bytes_bool':ack['bytes']=True
            elif failure=='hash':ack['sha256']='0'*64
            elif failure=='counts':ack['counts']['extra']=1
            elif failure=='counts_bool':ack['counts']['node_ids']=True
            elif failure=='chunks':ack['chunks']+=1
            elif failure=='missing':path.unlink()
            elif failure=='content':path.write_bytes(b'wrong')
            else:
                frame=json.loads(path.read_bytes().splitlines()[0]);objects=frame['records']['elements']
                if failure=='frame_schema':frame['schema_version']=107
                elif failure=='field':frame['field']='way_ids'
                elif failure=='offset':frame['offset']=1
                elif failure=='offset_bool':frame['offset']=False
                elif failure=='records':frame['records']=[]
                elif failure=='count':objects.pop()
                elif failure=='kind':objects[0]['type']='way'
                elif failure=='identity':objects[0]['id']=True
                elif failure=='duplicate':objects[-1]['id']=objects[0]['id']
                elif failure=='tag_keys':objects[0]['tag_keys']=['wrong']
                raw=json.dumps(frame,separators=(',',':')).encode()+b'\n'
                if failure=='newline':raw=raw[:-1]
                elif failure=='trailing':raw+=b'x'
                path.write_bytes(raw);ack['bytes']=len(raw);ack['sha256']=hashlib.sha256(raw).hexdigest()
            return ack
        monkeypatch.setattr(session,'dataset_publication_file',corrupt)
        with pytest.raises(ValueError):read(session,files)
        assert session.stats()==before
    assert directories and not any(p.exists() for p in directories)
