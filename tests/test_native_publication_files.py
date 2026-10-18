"""File-backed extra-node selection preserves the conservative publication view."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium
from test_connected_waterbodies_rust import data, CASES
from test_compact_python_region import export
from test_native_regional_driver import data as rivers, build
from test_native_area_dataset_lifetime import sources
from test_retained_area_index import threads


def file(tmp_path, identity, path_ids):
    directory=tmp_path/identity;directory.mkdir(exist_ok=True);path=directory/'river.json'
    value={'wikidata_id':None if identity.startswith(('R','W')) else identity,
           **({'river_id':identity} if identity.startswith(('R','W')) else {}),
           'main_path':path_ids,'metadata':{'keep':[2**1000,-0.0,1e-7,'Straße 🦖']}}
    path.write_text(json.dumps(value,ensure_ascii=False))
    return {'river_id':identity,'input_path':str(path)}


@pytest.mark.parametrize('case',[case for case in CASES if case!='nonfinite'])
def test_selection_and_export_match_existing_selector(case,worker,tmp_path):
    dataset,success=data(case);catalogue=build_catalogue(dataset)
    features=[f for f in catalogue['features'] if f['properties']['wikidata_id'] in success and f.get('geometry')]
    options={'river_way_ids':sorted({w for f in features for w in f['properties']['osm_way_ids']}),
             'river_bounds':[f['bbox'] for f in features]}
    files=[file(tmp_path,'Q1',[1,4,4,-3,999]),file(tmp_path,'R2',[4,2])]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats()
        expected=session.dataset_publication_select('region',**options,extra_node_ids=[-3,1,2,4,999])
        actual=session.dataset_publication_files('region',**options,files=iter(files))
        assert actual==expected
        assert export(session,actual).to_overpass_json()==export(session,expected).to_overpass_json()
        assert session.stats()==before


@pytest.mark.parametrize('identity',['Q1','R2','W3','QStraße🦖'])
@pytest.mark.parametrize('variant',['normal','duplicates','negative_zero','unused_large'])
def test_raw_model_semantics(identity,variant,worker,tmp_path):
    dataset,_=data('base');request=file(tmp_path,identity,[4,1,4])
    path=Path(request['input_path']);text=path.read_text()
    if variant=='duplicates':
        text=text[:-1]+',"main_path":[2,1],"'+('river_id' if identity.startswith(('R','W')) else 'wikidata_id')+'":'+json.dumps(identity)+'}'
    elif variant=='negative_zero':text=text.replace('"main_path": [4, 1, 4]','"main_path": [-0, 1]')
    elif variant=='unused_large':text=text[:-1]+',"unused":1e999}'
    path.write_text(text)
    ids=[2,1] if variant=='duplicates' else [0,1] if variant=='negative_zero' else [4,1]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset)
        expected=session.dataset_publication_select('region',extra_node_ids=ids)
        assert session.dataset_publication_files('region',files=[request])==expected
    assert path.read_text()==text


@pytest.mark.parametrize('failure',['schema','key','limit','max_limit','missing','identity','null_identity','standalone_identity',
    'empty_identity','long_identity','missing_main','main_object','float','bool','string','huge','extra_file','extra_packet',
    'late_file','bounds','truncated'])
def test_native_errors_are_read_only(failure,worker,tmp_path):
    dataset,_=data('base');item=file(tmp_path,'Q1',[1,2]);path=Path(item['input_path']);model=json.loads(path.read_text())
    packet={'op':'dataset_publication_files','schema_version':107,'key':'region','files':[item],
            'river_way_ids':[],'river_bounds':[],'input_limit_bytes':65536}
    if failure=='schema':packet['schema_version']=106
    elif failure=='key':packet['key']='caller'
    elif failure=='limit':packet['input_limit_bytes']=2
    elif failure=='max_limit':packet['input_limit_bytes']=2**64-1
    elif failure=='missing':item['input_path']=str(tmp_path/'missing')
    elif failure=='identity':model['wikidata_id']='Q2'
    elif failure=='null_identity':model['wikidata_id']=None
    elif failure=='standalone_identity':item['river_id']='R2';model['river_id']='R2'
    elif failure=='empty_identity':item['river_id']=''
    elif failure=='long_identity':item['river_id']='Q'+'a'*256
    elif failure=='missing_main':model.pop('main_path')
    elif failure=='main_object':model['main_path']={}
    elif failure in {'float','bool','string','huge'}:model['main_path']=[{'float':1.0,'bool':True,'string':'1','huge':2**1000}[failure]]
    elif failure=='extra_file':item['extra']=None
    elif failure=='extra_packet':packet['extra']=None
    elif failure=='late_file':packet['files'].append({'river_id':'Q2','input_path':str(tmp_path/'missing')})
    elif failure=='bounds':packet['river_bounds']=[[2,0,1,1]]
    path.write_text(json.dumps(model))
    if failure=='truncated':path.write_text('{')
    previous=path.read_bytes()
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError):session.operation(packet)
        if failure=='extra_packet':
            # A malformed outer operation follows the existing fatal framing contract.
            assert session._closed
        else:
            assert session.stats()==before and session.get('caller')=={'keep':True}
            assert session.dataset_publication_select('region',extra_node_ids=[1])['node_ids']
    assert path.read_bytes()==previous


@pytest.mark.parametrize('failure',['schema','bool','key','extra','selection','ids','id_bool','id_range','duplicate','fields'])
def test_response_validation_prevents_export(failure,worker,tmp_path,monkeypatch):
    dataset,_=data('base');item=file(tmp_path,'Q1',[1,2])
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset);before=session.stats();operation=session.operation
        def corrupt(packet,**kw):
            result=operation(packet,**kw)
            if packet['op']!='dataset_publication_files':return result
            if failure=='schema':result['schema_version']=106
            elif failure=='bool':result['schema_version']=True
            elif failure=='key':result['key']='caller'
            elif failure=='extra':result['extra']=None
            elif failure=='selection':result['selection']=[]
            elif failure=='ids':result['selection']['node_ids']={}
            elif failure=='id_bool':result['selection']['node_ids']=[True]
            elif failure=='id_range':result['selection']['node_ids']=[2**63]
            elif failure=='duplicate':result['selection']['node_ids']=[1,1]
            elif failure=='fields':result['selection']['extra']=[]
            return result
        monkeypatch.setattr(session,'operation',corrupt)
        with pytest.raises(ValueError):session.dataset_publication_files('region',files=[item])
        assert session.stats()==before


def test_adapter_uses_files_without_python_model_reads(worker,tmp_path,monkeypatch):
    dataset=rivers();catalogue=build_catalogue(dataset);dirs=[]
    for identity in ['QTEST','QOTHER']:
        item=file(tmp_path,identity,[next(iter(dataset.nodes))]);dirs.append(Path(item['input_path']).parent)
    with RustWorkerSession(worker) as session:
        index=RetainedRegionalIndex(deepcopy(dataset),session,owns_dataset=True)
        try:
            features=[f for f in catalogue['features'] if f.get('geometry') and
                      (f['properties'].get('river_id') or f['properties'].get('wikidata_id')) in {'QTEST','QOTHER'}]
            selection=session.dataset_publication_select(index.key,
                river_way_ids=sorted({w for f in features for w in f['properties']['osm_way_ids']}),
                river_bounds=[f['bbox'] for f in features],extra_node_ids=[next(iter(dataset.nodes))])
            expected=index.export_records(selection).to_overpass_json();index.release_python_region()
            def forbidden(*a,**kw):raise AssertionError('Python model read or extra-node selection')
            original=Path.open
            def guarded(self,*a,**kw):
                if self.name=='river.json':return forbidden()
                return original(self,*a,**kw)
            monkeypatch.setattr(Path,'open',guarded);monkeypatch.setattr(session,'dataset_publication_select',forbidden)
            assert index.publication_dataset(catalogue,iter(dirs)).to_overpass_json()==expected
        finally:index.close()


def test_empty_files_use_existing_conservative_selection(worker):
    dataset,_=data('base')
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset)
        assert session.dataset_publication_files('region')==session.dataset_publication_select('region')


@pytest.mark.parametrize('failure',['request','response'])
def test_pipeline_failure_releases_source_and_area_index(failure,worker,osmium,tmp_path,monkeypatch):
    rivers_path,areas_path=sources(tmp_path,osmium)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();select=session.dataset_publication_files
        def fail(*a,**kw):
            if failure=='request':raise ValueError('publication files failed')
            select(*a,**kw);raise ValueError('invalid publication file selection')
        monkeypatch.setattr(session,'dataset_publication_files',fail)
        with pytest.raises(ValueError):build(None,tmp_path/'out',session,retained=True,
            native_region_pbf_paths=[rivers_path],native_area_pbf_paths=[areas_path],osmium_command=osmium,
            structural_qa_backend='rust',native_model_batch_size=2)
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}
    assert not (tmp_path/'out'/'waterbodies').exists()
