"""Public retained model APIs and opt-in pipeline integration."""
from copy import deepcopy
import json
import pytest
from riverfahrplan import hydrology,pipeline,graph,qa,metadata,geojson
from riverfahrplan.native_model import build_native_river_model,read_native_river_model
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker,osmium,pbf_fixtures,reference
from test_pipeline_backends_rust import run_case


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_public_dataset_entry(name,filename,identity,old,worker,monkeypatch):
    data=reference.load_case(filename,old);before=deepcopy(data.to_overpass_json())
    expected=hydrology.build_river_model(data,graph.build_graph(data,identity),identity).as_dict()
    def forbidden(*a,**k):raise AssertionError('Python graph/model/geometry executed')
    monkeypatch.setattr(graph,'build_graph',forbidden);monkeypatch.setattr(hydrology,'build_river_model',forbidden)
    monkeypatch.setattr(hydrology.GEOD,'inv',forbidden)
    assert build_native_river_model(data,identity,rust_command=worker).as_dict()==expected
    assert data.to_overpass_json()==before


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_public_direct_pbf_entry(name,filename,identity,old,worker,osmium,tmp_path,monkeypatch):
    from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
    source=pbf_fixtures.make_pbf(reference.load_case(filename,old).to_overpass_json(),tmp_path/'input.pbf',osmium)
    loaded=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=hydrology.build_river_model(loaded,graph.build_graph(loaded,identity),identity).as_dict()
    def forbidden(*a,**k):raise AssertionError('Python dataset/model executed')
    monkeypatch.setattr(hydrology,'build_river_model',forbidden);monkeypatch.setattr('riverfahrplan.osm.OsmDataset',forbidden)
    assert read_native_river_model([source],identity,rust_command=worker,osmium_command=osmium).as_dict()==expected


def test_pipeline_blocks_python_algorithms(worker,tmp_path,monkeypatch):
    data=reference.load_case('simple_river.json');expected=run_case(data,'QTEST',tmp_path/'python','python',worker)
    def forbidden(*a,**k):raise AssertionError('Python algorithm executed')
    for module,name in [(pipeline,'build_graph'),(pipeline,'build_river_model'),(graph,'build_graph'),
        (hydrology,'build_river_model'),(metadata,'collect_osm_metadata_python'),(qa,'collect_osm_qa_findings_python'),(geojson,'river_geojson_python')]:
        monkeypatch.setattr(module,name,forbidden)
    monkeypatch.setattr(hydrology.GEOD,'inv',forbidden)
    assert run_case(data,'QTEST',tmp_path/'native','native',worker)==expected


@pytest.mark.parametrize('case',['base','reverse','two_components','competing_external'])
@pytest.mark.parametrize('identity',['QSOURCE','QTARGET'])
def test_transfer_artifact_order(case,identity,worker,tmp_path):
    from test_transfers_rust import data
    d=data(case)
    assert run_case(d,identity,tmp_path/'native','native',worker)==run_case(d,identity,tmp_path/'python','python',worker)


@pytest.mark.parametrize('fork',[False,True])
def test_side_artifact_order(fork,worker,tmp_path):
    from test_side_point_events_rust import side_data
    d=side_data(fork)
    assert run_case(d,'QTEST',tmp_path/'native','native',worker)==run_case(d,'QTEST',tmp_path/'python','python',worker)


@pytest.mark.parametrize('seed',range(20))
def test_generated_full_precision_inputs(seed,worker):
    from test_model_side_networks_rust import topology_data
    from riverfahrplan.osm import OsmNode,OsmWay
    import random
    rng=random.Random(seed);d=topology_data('empty');nodes=[1,2,3,*range(10,16)]
    for n in nodes:d.nodes[n]=OsmNode(n,10+rng.random()*.01,51+rng.random()*.01)
    edges=[(a,b) for a in nodes for b in nodes if a!=b and rng.random()<.18]
    for wid,(a,b) in zip(rng.sample(range(1000,10000),len(edges)),edges):d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side'})
    expected=hydrology.build_river_model(d,graph.build_graph(d,'QMAIN'),'QMAIN').as_dict()
    assert build_native_river_model(d,'QMAIN',rust_command=worker).as_dict()==expected


def test_reused_session_cleanup(worker):
    data=reference.load_case('simple_river.json')
    with RustWorkerSession(worker) as s:
        s.put('keep',{'message':'owned by caller'});before=s.stats()
        for _ in range(3):assert build_native_river_model(data,'QTEST',rust_command=s).name=='Testfluss'
        assert s.stats()==before
        with pytest.raises(ValueError):build_native_river_model(data,'QABSENT',rust_command=s)
        assert s.stats()==before and s.get('keep')=={'message':'owned by caller'}


@pytest.mark.parametrize('change',['schema','duplicate_node','duplicate_way','duplicate_relation','bad_member','bad_node_id','non_object','extra','key_collision','limit'])
def test_import_failures_keep_existing_dataset(change,worker):
    d=reference.load_case('simple_river.json')
    with RustWorkerSession(worker,cache_limit_bytes=1024 if change=='limit' else 256*1024*1024) as s:
        if change=='limit':
            with pytest.raises(ValueError,match='limit'):s.import_dataset('data',d)
            assert s.stats()['retained_datasets']==0
            return
        s.import_dataset('data',d);before=s.stats();original=s.operation;packets=[]
        s.operation=lambda operation,**kwargs:packets.append(operation)
        s.import_dataset('data',d);s.operation=original
        packet=packets[0];raw=packet['dataset']
        if change=='schema':raw['schema_version']=0
        if change=='duplicate_node':raw['nodes'].append(raw['nodes'][0])
        if change=='duplicate_way':raw['ways'].append(raw['ways'][0])
        if change=='duplicate_relation':raw['relations'].append(raw['relations'][0])
        if change=='bad_member':raw['relations'][0]['members'][0]['ref']=True
        if change=='bad_node_id':raw['nodes'][0]['id']=1.5
        if change=='non_object':packet['dataset']=[]
        if change=='extra':raw['nodes'][0]['extra']=0
        if change=='key_collision':s.put('value',{});packet['key']='value';before=s.stats()
        with pytest.raises(ValueError):s.operation(packet)
        assert s.stats()==before
        s.dataset_model_start('data','QTEST',save_as='proof')


@pytest.mark.parametrize('choice',['native','rust','python'])
def test_backend_fingerprint(choice,worker):
    from riverfahrplan.build_cache import backend_fingerprint
    assert backend_fingerprint({'model':choice},worker)['components']['model']==choice


def test_native_incremental_cache_and_resume_guard(worker,tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    from riverfahrplan.build_cache import STATE_FILE
    d=reference.load_case('simple_river.json');root=tmp_path/'site'
    def build(backend):
        return build_regional_site(d,root,default_web_dir(),wikidata_ids=['QTEST'],model_backend=backend,rust_command=worker,incremental=True)
    assert build('python')['summary']['reused_rivers']==0
    assert build('native')['summary']['reused_rivers']==0
    assert build('native')['summary']['reused_rivers']==1
    assert json.loads((root/'rivers/QTEST'/STATE_FILE).read_text())['backends']['components']['model']=='native'
    assert build('rust')['summary']['reused_rivers']==0
    assert build('native')['summary']['reused_rivers']==0
    with pytest.raises(ValueError,match='resume'):
        build_regional_site(d,root,default_web_dir(),model_backend='native',rust_command=worker,resume=True)


def test_cli_rerenders_existing_model(worker,tmp_path,monkeypatch):
    import sys
    from riverfahrplan import cli
    d=reference.load_case('simple_river.json');model=build_native_river_model(d,'QTEST',rust_command=worker)
    source=tmp_path/'input.json';source.write_text(json.dumps(model.as_dict()));outputs=[]
    for backend in ('python','native'):
        path=tmp_path/(backend+'.svg')
        monkeypatch.setattr(sys,'argv',['riverfahrplan','--river-json-input',str(source),'--svg-output',str(path),
            '--model-backend',backend,'--rust-command',str(worker),'--quiet'])
        assert cli.main()==0;outputs.append(path.read_bytes())
    assert outputs[0]==outputs[1]


def test_missing_configuration_preserves_output(tmp_path):
    d=reference.load_case('simple_river.json');path=tmp_path/'river.json';path.write_text('previous')
    with pytest.raises(ValueError,match='rust-command'):pipeline.process('QTEST',d,path,tmp_path/'river.svg',model_backend='native')
    assert path.read_text()=='previous'
