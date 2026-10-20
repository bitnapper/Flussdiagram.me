"""Native publication transfers facts and file bindings, never a RiverModel."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from riverfahrplan import native_model, pipeline, svg_renderer as svg
from riverfahrplan.model import RiverModel
from riverfahrplan.native_publication import NativePublicationView, read_view
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.publication_file_rust import _read
from riverfahrplan.json_writer_rust import write_model_json
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts
from test_retained_model_svg import native_model_fixture
from test_retained_model_geojson import retained
from test_svg_single_plan import options


@contextmanager
def prepared(session, source, identity, root, osmium, workers=1):
    root.mkdir(parents=True, exist_ok=True)
    pbf=pbf_fixtures.make_pbf(source.to_overpass_json(), root/'input.pbf', osmium)
    region=RetainedRegionalIndex(OsmDataset(),session,[pbf],osmium,owns_dataset=True,native_preparation=True)
    try:
        publication=dict(output_path=str(root/'records.jsonl'),metadata_output_path=str(root/'metadata.json'),
            geojson_output_path=str(root/'native.geojson'),record_limit_bytes=session._response_limit)
        row=session.dataset_regional_model_batch(region.key,[dict(river_id=identity,save_as='held',publication=publication)],
            include_graph=True,workers=workers,prepare_qa=True,prepare_publication=True,prepare_geojson=True,prepare_metadata=True)['jobs'][0]
        assert row['status']=='ok',row
        dataset=_read(Path(publication['output_path']),row['publication'],'held',session._response_limit)
        yield region,dataset,row,{'path':Path(publication['metadata_output_path']),'ack':row['metadata']},\
            {'path':Path(publication['geojson_output_path']),'ack':row['geojson']}
    finally:
        session.drop('held');region.close()


@pytest.mark.parametrize('workers',[1,2])
@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_compact_publication_matches_legacy_bytes_and_messages_without_model_restore(name,filename,identity,old,workers,worker,osmium,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as session:
        before=session.stats()
        with prepared(session,reference.load_case(filename,old),identity,tmp_path/'input',osmium,workers) as (_,dataset,row,metadata,geojson):
            old_dir=tmp_path/'old';new_dir=tmp_path/'new';old_dir.mkdir();new_dir.mkdir()
            opts=dict(model_backend='native',rust_command=session,native_model_key='held',prepared_metadata=metadata,
                      prepared_geojson=geojson,prepared_qa=row['qa'],layout_preset='metro')
            old_messages=[];new_messages=[]
            expected=pipeline.process(identity,dataset,old_dir/'river.json',old_dir/'river.svg',geojson_path=old_dir/'river.geojson',progress=old_messages.append,**opts)
            assert isinstance(expected,RiverModel)
            def forbidden(*args,**kwargs):raise AssertionError('complete Python model transferred or restored')
            monkeypatch.setattr(native_model,'_restore',forbidden)
            monkeypatch.setattr(RiverModel,'from_dict',forbidden)
            monkeypatch.setattr(session,'model_publication',forbidden)
            requests=[];json_file=session.model_json_file;svg_file=session.model_svg_file
            def measured_json(key,identity,request):
                assert request['schema_version']==126 and 'metadata_json' not in request
                requests.append(request);return json_file(key,identity,request)
            def measured_svg(key,identity,request):
                assert request['schema_version']==125 and 'event_tokens' not in request and 'passage_tokens' not in request
                assert 'model' not in request['plan_request'] and 'y_queries' not in request['plan_request']
                requests.append(request);return svg_file(key,identity,request)
            monkeypatch.setattr(session,'model_json_file',measured_json);monkeypatch.setattr(session,'model_svg_file',measured_svg)
            actual=pipeline.process(identity,dataset,new_dir/'river.json',new_dir/'river.svg',geojson_path=new_dir/'river.geojson',
                progress=new_messages.append,compact_native_publication=True,**opts)
            assert isinstance(actual,NativePublicationView) and not hasattr(actual,'events') and not hasattr(actual,'as_dict')
            assert {p.name:p.read_bytes() for p in old_dir.iterdir()}=={p.name:p.read_bytes() for p in new_dir.iterdir()}
            assert [m.replace(str(old_dir),'TARGET') for m in old_messages]==[m.replace(str(new_dir),'TARGET') for m in new_messages]
            assert len(requests)==2
        assert session.stats()==before


@pytest.mark.parametrize('workers',[1,2])
def test_full_build_standalone_and_warm_hits_skip_all_model_restore(workers,worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    opts=dict(structural_qa_backend='rust',native_region_pbf_paths=[path],osmium_command=osmium,boundary_dataset=boundary(),
              native_model_batch_size=2,native_model_workers=workers,standalone_svg=True)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex,'_compact_native_publication',False)
            expected=build(None,tmp_path/'old',session,retained=True,**opts)
        def forbidden(*args,**kwargs):raise AssertionError('native build reconstructed a Python model')
        monkeypatch.setattr(native_model,'_restore',forbidden);monkeypatch.setattr(session,'model_publication',forbidden)
        monkeypatch.setattr(RiverModel,'from_dict',forbidden)
        actual=build(None,tmp_path/'new',session,retained=True,**opts)
        assert actual['summary']['failed_rivers']==expected['summary']['failed_rivers']==0
        assert actual['qa']==expected['qa'] and actual['summary']==expected['summary']
        assert artifacts(tmp_path/'old')==artifacts(tmp_path/'new')
        states=lambda root:{p.parent.name:json.loads(p.read_text()) for p in root.rglob('.render-state.json')}
        assert states(tmp_path/'old')==states(tmp_path/'new')
        warm=build(None,tmp_path/'new',session,retained=True,incremental=True,**opts)
        assert warm['summary']['reused_rivers']==2 and session.stats()==before


@pytest.mark.parametrize('fault',['schema','key','identity','fields','path','orientation','count_bool','count_negative','diagnostic','source','length'])
def test_invalid_view_is_rejected_without_changing_owner(fault,worker,osmium,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as session:
        with prepared(session,reference.load_case('simple_river.json'),'QTEST',tmp_path,osmium) as _:
            original=session.model_publication_view;before=session.stats()
            def bad(key,identity):
                value=original(key,identity)
                if fault=='schema':value['schema_version']=True
                elif fault=='key':value['key']='other'
                elif fault=='identity':value['river_id']='OTHER'
                elif fault=='fields':value['model']={}
                elif fault=='path':value['facts']['main_path']=[True,False]
                elif fault=='orientation':value['facts']['main_path'].reverse()
                elif fault=='count_bool':value['counts']['events']=True
                elif fault=='count_negative':value['counts']['branches']=-1
                elif fault=='diagnostic':value['diagnostic_branches']=[{}]
                elif fault=='source':value['source_waterbody']={'name':None,'object_type':[],'osm_id':1}
                elif fault=='length':value['facts']['main_length_km']=float('nan')
                return value
            monkeypatch.setattr(session,'model_publication_view',bad)
            with pytest.raises(ValueError):read_view(session,'held','QTEST')
            assert session.stats()==before


@pytest.mark.parametrize('fault',['hash','bytes','key','identity','schema','missing','limit','canonical'])
def test_changed_metadata_never_replaces_previous_json(fault,worker,osmium,tmp_path):
    with RustWorkerSession(worker) as session:
        with prepared(session,reference.load_case('simple_river.json'),'QTEST',tmp_path/'input',osmium) as (_,_,_,metadata,_):
            view=read_view(session,'held','QTEST');value=deepcopy(metadata);before=session.stats()
            target=tmp_path/'river.json';target.write_bytes(b'previous')
            if fault=='hash':value['path'].write_bytes(value['path'].read_bytes()+b' ')
            elif fault=='bytes':value['ack']['bytes']+=1
            elif fault=='key':value['ack']['key']='other'
            elif fault=='identity':value['ack']['river_id']='OTHER'
            elif fault=='schema':value['ack']['schema_version']=124
            elif fault=='missing':value['path'].unlink()
            elif fault=='limit':value['ack']['bytes']=session._response_limit+1
            elif fault=='canonical':
                content=value['path'].read_bytes()+b'\n';value['path'].write_bytes(content)
                value['ack'].update(bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
            with pytest.raises(ValueError):write_model_json(view,target,backend='rust',rust_command=session,
                retained_model_key='held',prepared_metadata=value)
            assert target.read_bytes()==b'previous' and session.stats()==before and not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('preset',['compact','wide','metro'])
@pytest.mark.parametrize('case',['full','oxbow','equal_records'])
def test_native_svg_tokens_match_restored_model_reference(preset,case,worker,tmp_path):
    source=native_model_fixture()
    if case=='oxbow':source.passages.append(replace(source.passages[0],kind='oxbow'))
    if case=='equal_records':
        source.events.extend([source.events[0],source.events[0]])
        source.passages.extend([source.passages[0],source.passages[0]])
    with RustWorkerSession(worker) as session:
        session.put('held',retained(source));model=RiverModel.from_dict(session.get('held',pointer='/model'))
        old=tmp_path/'old.svg';new=tmp_path/'new.svg'
        svg.render_svg(model,old,backend='compare',rust_command=session,retained_model_key='held',layout_preset=preset)
        view=SimpleNamespace(name=model.name,wikidata_id=model.wikidata_id)
        svg.render_svg(view,new,backend='rust',rust_command=session,retained_model_key='held',native_publication=True,layout_preset=preset)
        assert new.read_bytes()==old.read_bytes()


@pytest.mark.parametrize('fault',['schema','key','hash','identity','path','bytes','file','file_identity'])
def test_bad_prepared_json_ack_keeps_previous_target(fault,worker,osmium,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as session:
        with prepared(session,reference.load_case('simple_river.json'),'QTEST',tmp_path/'input',osmium) as (_,_,_,metadata,_):
            view=read_view(session,'held','QTEST');target=tmp_path/'river.json';target.write_bytes(b'previous')
            before=session.stats();original=session.model_json_file
            def bad(key,identity,request):
                value=original(key,identity,request)
                if fault=='schema':value['schema_version']=97
                elif fault=='key':value['key']='other'
                elif fault=='hash':value['sha256']='0'*64
                elif fault=='identity':value['river_id']='OTHER'
                elif fault=='path':value['output_path']=str(target)
                elif fault=='bytes':value['bytes']+=1
                else:
                    path=Path(request['output_path'])
                    if fault=='file':content=b'broken'
                    else:
                        data=json.loads(path.read_text());data['wikidata_id']='OTHER';content=json.dumps(data).encode()
                    path.write_bytes(content);value.update(bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
                return value
            monkeypatch.setattr(session,'model_json_file',bad)
            with pytest.raises(ValueError):write_model_json(view,target,backend='rust',rust_command=session,retained_model_key='held',prepared_metadata=metadata)
            assert target.read_bytes()==b'previous' and session.stats()==before and not list(tmp_path.glob('.riverfahrplan-*'))


def test_compare_keeps_independent_complete_model_path(worker,osmium,tmp_path,monkeypatch):
    with RustWorkerSession(worker) as session:
        with prepared(session,reference.load_case('simple_river.json'),'QTEST',tmp_path/'input',osmium) as (_,dataset,row,metadata,geojson):
            def forbidden(*args,**kwargs):raise AssertionError('compare used compact view')
            monkeypatch.setattr(session,'model_publication_view',forbidden)
            model=pipeline.process('QTEST',dataset,tmp_path/'river.json',tmp_path/'river.svg',geojson_path=tmp_path/'river.geojson',
                model_backend='native',rust_command=session,native_model_key='held',prepared_metadata=metadata,
                prepared_geojson=geojson,prepared_qa=row['qa'],compact_native_publication=True,
                metadata_backend='compare',qa_backend='compare',geojson_backend='compare',model_json_backend='compare')
            assert isinstance(model,RiverModel)
