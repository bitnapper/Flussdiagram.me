"""Compact publication transfer keeps model, topology facts and owner handles."""
from copy import deepcopy
import pytest

from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from native_model_reference import read_retained_native_model
from riverfahrplan.publication_graph import decode, PublicationGraph
from riverfahrplan import pipeline, qa
from test_graph_rust import worker, reference
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data
from test_model_qa_rust import prepared, CASES as QA_CASES


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
@pytest.mark.parametrize('workers',[1,2])
def test_view_matches_full_graph_and_model_without_retained_mutations(name,filename,identity,old,workers,worker):
    with RustWorkerSession(worker) as s:
        before=prepare(s,reference.load_case(filename,old))
        row=s.dataset_regional_model_batch('region',[job(identity)],include_graph=True,workers=workers)['jobs'][0]
        assert row['status']=='ok',row
        retained=s.stats()
        graph,model=read_retained_native_model(s,'result',identity)
        context,actual=read_retained_native_publication(s,'result',identity)
        assert not hasattr(context,'graph') and not hasattr(context,'directed_votes')
        assert (context.node_count,context.edge_count)==(graph.graph.number_of_nodes(),graph.graph.number_of_edges())
        assert list(context.main_way_ids)==list(graph.main_way_ids)
        assert list(context.main_edge_keys)==list(graph.main_edge_keys)
        assert actual.as_dict()==model.as_dict()
        assert s.stats()==retained
        s.drop('result');assert s.stats()==before


@pytest.mark.parametrize('case',QA_CASES)
@pytest.mark.parametrize('backend',['python','rust','compare'])
def test_qa_uses_only_publication_topology_facts(case,backend,worker):
    dataset,graph,model=prepared(case)
    context=PublicationGraph(len(dataset.nodes),len(graph.main_edge_keys),graph.main_way_ids,graph.main_edge_keys)
    assert qa.collect_osm_qa_findings(dataset,context,model,backend=backend,rust_command=worker)==qa.collect_osm_qa_findings(dataset,graph,model,backend=backend,rust_command=worker)


@pytest.mark.parametrize('backend',['python','rust','compare'])
def test_pipeline_uses_compact_view_without_full_get_or_graph_decode(backend,worker,tmp_path,monkeypatch):
    dataset=data()
    def run(directory,**options):
        directory.mkdir()
        model=pipeline.process('QTEST',dataset,directory/'river.json',directory/'river.svg',
            geojson_path=directory/'river.geojson',model_backend='native',qa_backend=backend,**options)
        return model.as_dict(),{p.name:p.read_bytes() for p in directory.iterdir()}
    with RustWorkerSession(worker) as s:
        prepare(s,dataset)
        s.dataset_regional_model_batch('region',[job()],include_graph=True)
        import riverfahrplan.native_model as native
        modern=native.read_retained_native_publication
        def legacy(session,key,identity):
            graph,model=read_retained_native_model(session,key,identity)
            return PublicationGraph(graph.graph.number_of_nodes(),graph.graph.number_of_edges(),
                graph.main_way_ids,graph.main_edge_keys),model
        monkeypatch.setattr(native,'read_retained_native_publication',legacy)
        expected=run(tmp_path/'before',rust_command=s,native_model_key='result')
        monkeypatch.setattr(native,'read_retained_native_publication',modern)
        before=s.stats();get=s.get
        def guarded(key,**kwargs):
            if key=='result':raise AssertionError('full retained result fetched')
            return get(key,**kwargs)
        monkeypatch.setattr(s,'get',guarded)
        import riverfahrplan.native_model as native
        monkeypatch.setattr(native,'_decode',lambda *a,**kw: (_ for _ in ()).throw(AssertionError('NetworkX graph decoded')))
        assert run(tmp_path/'after',rust_command=s,native_model_key='result')==expected
        assert s.stats()==before


def test_owner_identity_and_raw_protocol_errors_leave_handles_unchanged(worker):
    with pytest.raises(ValueError,match='caller-owned'):
        read_retained_native_publication(worker,'key','QTEST')
    with RustWorkerSession(worker) as s:
        prepare(s,data());s.put('caller',{'keep':True})
        s.dataset_regional_model_batch('region',[job()],include_graph=True)
        before=s.stats()
        for packet in [
            {'op':'model_publication','schema_version':86,'key':'result','river_id':'QTEST'},
            {'op':'model_publication','schema_version':87,'key':'result','river_id':'QOTHER'},
            {'op':'model_publication','schema_version':87,'key':'caller','river_id':'QTEST'},
            {'op':'model_publication','schema_version':87,'key':'missing','river_id':'QTEST'},
        ]:
            with pytest.raises(ValueError):s.operation(packet)
            assert s.stats()==before
        assert s.get('caller')=={'keep':True}
        assert read_retained_native_publication(s,'result','QTEST')[1].wikidata_id=='QTEST'


@pytest.mark.parametrize('change',[
    {'node_count':True},{'edge_count':-1},{'node_count':1},
    {'main_edge_order':[[2,1]]},{'main_edge_order':[[1,1]]},
    {'main_edge_order':[[1,2],[1,2]]},{'main_way_ids':[1,1]},
    {'main_way_ids':[True]},{'main_way_parts':{'direct':[2],'included':[],'excluded':[]}},
    {'main_edge_order':[[1,2.5]]},{'main_way_parts':False},
])
def test_invalid_compact_topology_is_rejected(change):
    value={'node_count':2,'edge_count':1,'main_way_ids':[1],
           'main_way_parts':None,'main_edge_order':[[1,2]]}
    value.update(deepcopy(change))
    with pytest.raises(ValueError):decode(value)


class Capture:
    def __init__(self,queue):self.queue=queue;self.sizes=[]
    def put(self,*args,**kwargs):return self.queue.put(*args,**kwargs)
    def get(self,*args,**kwargs):
        status,payload=self.queue.get(*args,**kwargs)
        if status=='response':self.sizes.append(len(payload))
        return status,payload


def test_actual_response_frame_is_smaller_and_can_fit_below_full_graph_limit(worker):
    with RustWorkerSession(worker) as s:
        prepare(s,data());s.dataset_regional_model_batch('region',[job()],include_graph=True)
        s._responses=Capture(s._responses)
        full=s.get('result');full_bytes=s._responses.sizes[-1]
        view=s.model_publication('result','QTEST');view_bytes=s._responses.sizes[-1]
        assert view_bytes<full_bytes
        assert set(view['graph'])=={'node_count','edge_count','main_way_ids','main_way_parts','main_edge_order'}
    limit=view_bytes+16
    with RustWorkerSession(worker,response_limit_bytes=limit) as s:
        s.put('result',full)
        assert read_retained_native_publication(s,'result','QTEST')[1].wikidata_id=='QTEST'
        with pytest.raises(ValueError,match='byte limit|framing'):
            s.get('result')
        assert s.process.poll() is not None
