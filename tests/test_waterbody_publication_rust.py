"""One publication job preserves reference bytes and validates before adoption."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan import connected_waterbodies as water
from riverfahrplan import waterbody_publication_rust as native
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import CASES, data
from test_graph_rust import worker


def inputs(case='base'):
    dataset, ids = data(case); catalogue = build_catalogue(dataset, ids)
    return water.prepare_waterbodies_python(dataset, catalogue, ids), catalogue, {'rivers':[]}


def snapshot(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}


def river_files(root, manifest, variant='valid'):
    directory=root/'custom'; directory.mkdir(parents=True,exist_ok=True)
    model={'metadata':{'qa_findings':[]},'source_waterbody':None,'mouth_receiver':None}
    if variant=='qa':model['metadata']['qa_findings']=[{'code':'reversed_main_way','severity':'error'}]
    if variant in {'source','mouth'}:
        model['source_waterbody' if variant=='source' else 'mouth_receiver']={'object_type':'way','osm_id':20}
    geometry={'type':'LineString','coordinates':[[10.,51.],[10.01,51.],[10.02,51.]]}
    if variant=='multiline':geometry={'type':'MultiLineString','coordinates':[geometry['coordinates']]}
    geo={'features':[{'properties':{'feature_type':'main_stem','coordinate_order':'source_to_mouth'},'geometry':geometry}]}
    (directory/'river.json').write_text(json.dumps(model));(directory/'river.geojson').write_text(json.dumps(geo))
    manifest['rivers']=[{'wikidata_id':'Q1','artifacts':{'river_json':'custom/river.json','geojson':'custom/river.geojson'}}]
    if variant=='bad_model':(directory/'river.json').write_text('{')
    if variant=='bad_geo':(directory/'river.geojson').write_text('{')
    if variant=='missing':(directory/'river.json').unlink()


@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('standalone',[False,True])
def test_complete_publication_matches_python_and_previous_rust_loop(case,standalone,worker,tmp_path):
    original=inputs(case);results=[]
    with RustWorkerSession(worker) as session:
        for backend in ('python','reference-rust','rust'):
            prepared,catalogue,manifest=deepcopy(original);root=tmp_path/backend;root.mkdir()
            for record in prepared['records']:
                identity=record['model']['river_id'];directory=root/'waterbodies'/identity;directory.mkdir(parents=True)
                (directory/f'{identity}-standalone.svg').write_text('stale')
            features,entries=catalogue['features'],manifest['rivers'];findings=[]
            method=water._publish_prepared_waterbodies_reference if backend=='reference-rust' else water._publish_prepared_waterbodies
            count=method(prepared,catalogue,manifest,root,standalone_svg=standalone,findings=findings,
                backend='rust' if backend!='python' else 'python',rust_command=session)
            assert catalogue['features'] is features and manifest['rivers'] is entries
            results.append((count,json.dumps(prepared,ensure_ascii=False),json.dumps(catalogue,ensure_ascii=False),
                json.dumps(manifest,ensure_ascii=False),findings,snapshot(root)))
        assert not session.stats()['retained_values']
    assert results[0]==results[1]==results[2]


@pytest.mark.parametrize('variant',['valid','missing','bad_model','bad_geo','qa','source','mouth','multiline'])
@pytest.mark.parametrize('standalone',[False,True])
def test_published_river_artifacts_and_ordered_extensions(variant,standalone,worker,tmp_path):
    original=inputs();results=[]
    for backend in ('python','rust'):
        prepared,catalogue,manifest=deepcopy(original);root=tmp_path/backend;river_files(root,manifest,variant)
        catalogue['opaque']={'z':10**1000,'a':-0.0,'unicode':'Straße 🦖\r\n'};manifest['opaque']={'z':10**1000,'a':1e-7}
        water._publish_prepared_waterbodies(prepared,catalogue,manifest,root,standalone_svg=standalone,backend=backend,rust_command=worker)
        results.append((json.dumps(prepared,ensure_ascii=False),json.dumps(catalogue,ensure_ascii=False),json.dumps(manifest,ensure_ascii=False),snapshot(root)))
    assert results[0]==results[1]


def test_one_rpc_never_reads_or_resends_river_models_in_python(worker,tmp_path,monkeypatch):
    prepared,catalogue,manifest=inputs();river_files(tmp_path,manifest);original=Path.open
    def guarded(self,*a,**kw):
        if self.parent.name=='custom':raise AssertionError('Python opened a river artifact')
        return original(self,*a,**kw)
    monkeypatch.setattr(Path,'open',guarded)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();packets=[];operation=session.operation
        def capture(packet,**kw):packets.append(deepcopy(packet));return operation(packet,**kw)
        monkeypatch.setattr(session,'operation',capture)
        water._publish_prepared_waterbodies(prepared,catalogue,manifest,tmp_path,backend='rust',rust_command=session)
        assert len(packets)==1 and packets[0]['mode']=='--waterbody-publication'
        assert not {'rivers','model','geojson'} & packets[0]['request'].keys()
        monkeypatch.setattr(session,'operation',operation);assert session.stats()==before


@pytest.mark.parametrize('area',[0.0,-0.0,1e-6,2.0,1e16,1e20])
def test_radial_area_decimal_and_json_number_spelling(area,worker,tmp_path):
    results=[]
    for backend in ('python','rust'):
        prepared,catalogue,manifest=inputs();root=tmp_path/backend;prepared['records'][0]['model']['area_m2']=area
        water._publish_prepared_waterbodies(prepared,catalogue,manifest,root,backend=backend,rust_command=worker);results.append(snapshot(root))
    assert results[0]==results[1]


@pytest.mark.parametrize('failure',['schema','bool','count','extra','files','path','bytes','hash','missing',
    'model','geometry','manifest','catalogue','svg','standalone','diagram','ports','primary','center','unavailable','remove','extra_file','symlink'])
def test_bad_ack_or_staged_file_never_changes_public_or_caller_state(failure,worker,tmp_path,monkeypatch):
    prepared,catalogue,manifest=inputs();river_files(tmp_path,manifest)
    directory=tmp_path/'waterbodies/Q2';directory.mkdir(parents=True);(directory/'Q2-standalone.svg').write_text('old standalone')
    (tmp_path/'manifest.json').write_text('old manifest');state=deepcopy((prepared,catalogue,manifest));files=snapshot(tmp_path);run=native._run
    def corrupt(command,mode,request,timeout,*,decoder):
        def broken(value):
            if failure=='schema':value['schema_version']=110
            elif failure=='bool':value['count']=True
            elif failure=='count':value['count']+=1
            elif failure=='extra':value['extra']=None
            elif failure=='files':value['files'].pop()
            elif failure=='path':value['files'][0]['path']='../foreign'
            elif failure=='bytes':value['files'][0]['bytes']+=1
            elif failure=='hash':value['files'][0]['sha256']='0'*64
            elif failure=='diagram':value['diagrams'][0]['river_id']='foreign'
            elif failure=='ports':value['diagrams'][0]['data']['ports'][0]['river_id']='foreign'
            elif failure=='primary':value['diagrams'][0]['primary']='foreign'
            elif failure=='center':value['diagrams'][0]['data']['center']=[True,0]
            elif failure=='unavailable':value['diagrams'][0]['unavailable']=['foreign']
            elif failure=='remove':value['remove']=['foreign']
            else:
                staging=Path(request['staging_root'])/'result'
                if failure=='extra_file':(staging/'extra').write_text('extra')
                else:
                    name={'model':'waterbodies/Q2/waterbody.json','geometry':'waterbodies/Q2/Q2.geojson',
                        'manifest':'manifest.json','catalogue':'catalogue.geojson','standalone':'waterbodies/Q2/Q2-standalone.svg'}.get(failure,'waterbodies/Q2/Q2.svg')
                    path=staging/name
                    if failure=='missing':path.unlink()
                    elif failure=='symlink':path.unlink();path.symlink_to(tmp_path/'custom/river.json')
                    else:
                        path.write_text('{}' if path.suffix!='.svg' else '<svg />');ack=next(f for f in value['files'] if f['path']==name)
                        raw=path.read_bytes();ack.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            return decoder(value)
        return run(command,mode,request,timeout,decoder=broken)
    monkeypatch.setattr(native,'_run',corrupt)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        with pytest.raises(ValueError):water._publish_prepared_waterbodies(prepared,catalogue,manifest,tmp_path,backend='rust',rust_command=session,standalone_svg=True)
        assert session.stats()==before
    assert snapshot(tmp_path)==files and (prepared,catalogue,manifest)==state
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure',['schema','extra','input_limit','output_limit','geos','identity','late_geometry','unused_fallback_number','outside','symlink'])
def test_native_failures_clean_staging_and_keep_public_files(failure,worker,tmp_path,monkeypatch):
    prepared,catalogue,manifest=inputs('separate');river_files(tmp_path,manifest)
    state=deepcopy((prepared,catalogue,manifest));files=snapshot(tmp_path);run=native._run
    def broken(command,mode,request,timeout,*,decoder):
        if failure=='schema':request['schema_version']=110
        elif failure=='extra':request['extra']=None
        elif failure=='input_limit':request['input_limit_bytes']=2
        elif failure=='output_limit':request['output_limit_bytes']=2
        elif failure=='geos':request['geos_library']='/missing/geos.so'
        elif failure in {'identity','late_geometry','unused_fallback_number'}:
            plan=json.loads(request['prepared_json'])
            if failure=='identity':plan['records'][0]['model']['river_id']='../foreign'
            elif failure=='unused_fallback_number':plan['fallback']['Q999']={'unused':10**1000}
            else:plan['records'][1]['feature']['geometry']={'type':'Point','coordinates':[0,0]}
            request['prepared_json']=json.dumps(plan)
        else:
            entries=json.loads(request['manifest_json'])
            if failure=='outside':entries['rivers'][0]['artifacts']['river_json']='../foreign.json'
            else:
                outside=tmp_path.parent/'outside.json';outside.write_text('{}');link=tmp_path/'custom/link';link.symlink_to(outside)
                entries['rivers'][0]['artifacts']['river_json']='custom/link'
            request['manifest_json']=json.dumps(entries)
        return run(command,mode,request,timeout,decoder=decoder)
    monkeypatch.setattr(native,'_run',broken)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError):water._publish_prepared_waterbodies(prepared,catalogue,manifest,tmp_path,backend='rust',rust_command=session)
        assert session.stats()==before and session.get('caller')=={'keep':True}
    if failure=='symlink':(tmp_path/'custom/link').unlink()
    assert snapshot(tmp_path)==files and (prepared,catalogue,manifest)==state
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('content',['{"x":NaN}','{"x":Infinity}','{"x":1e999}','{"x":"\\ud800"}','{"x":'+str(10**1000)+'}'],ids=['nan','infinity','overflow','surrogate','integer'])
@pytest.mark.parametrize('missing_geo',[False,True])
def test_unserializable_river_values_preserve_previous_native_failure_or_fallback(content,missing_geo,worker,tmp_path):
    results=[]
    for batch in (False,True):
        prepared,catalogue,manifest=inputs();root=tmp_path/str(batch);river_files(root,manifest)
        (root/'custom/river.json').write_text(content)
        if missing_geo:(root/'custom/river.geojson').unlink()
        method=water._publish_prepared_waterbodies if batch else water._publish_prepared_waterbodies_reference
        with RustWorkerSession(worker) as session:
            if not missing_geo:
                with pytest.raises(ValueError):method(prepared,catalogue,manifest,root,backend='rust',rust_command=session)
            else:
                method(prepared,catalogue,manifest,root,backend='rust',rust_command=session);results.append(snapshot(root))
    if missing_geo:assert results[0]==results[1]
