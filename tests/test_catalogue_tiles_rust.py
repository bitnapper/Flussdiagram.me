"""Native web index/tile bytes, clipped geometry and retained browser versions."""
import json
from copy import deepcopy
from pathlib import Path
import random
import pytest
from shapely.geometry import shape
from riverfahrplan import catalogue_tiles, catalogue_tiles_rust
from test_passage_nodes_rust import fixtures
worker = fixtures.worker


def data(case):
    line={'type':'LineString','coordinates':[[-.1,.1],[.6,.1]]}
    props={'wikidata_id':'Q1','name':'Grenzfluss 🦖','diagram_available':True,'osm_relation_ids':[9007199254740993]}
    if case == 'boundary': line['coordinates']=[[0.,0.],[.5,0.]]
    if case == 'signed_zero': line['coordinates']=[[-0.,-0.],[.1,.1]]
    if case == 'multipart': line={'type':'MultiLineString','coordinates':[[[-.1,.1],[.6,.1]],[[.2,-.1],[.2,.6]]]}
    if case == 'collection': line={'type':'GeometryCollection','geometries':[line,{'type':'Point','coordinates':[0.,0.]}]}
    if case in {'polygon','island','multipolygon'}:
        props.update(entity_kind='waterbody',detail_available=True)
        line={'type':'Polygon','coordinates':[[[-.1,-.1],[.6,-.1],[.6,.6],[-.1,.6],[-.1,-.1]]]}
        if case == 'island': line['coordinates'].append([[.1,.1],[.2,.1],[.2,.2],[.1,.2],[.1,.1]])
        if case == 'multipolygon': line={'type':'MultiPolygon','coordinates':[line['coordinates'],[[[.7,.7],[.8,.7],[.8,.8],[.7,.7]]]]}
    bbox=list(shape(line).bounds)
    catalogue={'bbox':bbox,'features':[{'type':'Feature','id':'waterway-Q1','properties':props,'bbox':bbox,'geometry':line}]}
    manifest={'rivers':[{'wikidata_id':'Q1','name':'Grenzfluss 🦖','osm_relation_ids':[9007199254740993], 'osm_way_ids':[20],'lawa_ids':['42'],'mouth_receiver_name':'Große Aller','search_names':['Grenzbach']},
                        {'wikidata_id':None,'river_id':'R3','name':'Stollen','osm_relation_ids':[3],'osm_way_ids':[],'lawa_ids':[], 'artifacts':{'svg':'stollen/R3.svg'}},
                        {'wikidata_id':None,'river_id':'W10','name':'Testbach','osm_relation_ids':[],'osm_way_ids':[10,20],'lawa_ids':[], 'mouth_way_id':20},
                        {'wikidata_id':'Q2','river_id':'Q2','name':'See','osm_relation_ids':[],'osm_way_ids':[2],'lawa_ids':[],
                         'entity_kind':'waterbody','connected_river_ids':['Q1'],'diagram_available':True,'search_names':['Stausee'],'artifacts':{'river_json':'waterbodies/Q2/waterbody.json','svg':'waterbodies/Q2/Q2.svg'}}]}
    if case == 'empty': catalogue={'bbox':None,'features':[]}
    if case == 'missing_geometry': catalogue['features'][0]['geometry']=None
    return catalogue, manifest


def snapshot(path):
    return {str(p.relative_to(path)):p.read_bytes() for p in path.rglob('*') if p.is_file()}


@pytest.mark.parametrize('case',['line','boundary','signed_zero','multipart','collection','polygon','island','multipolygon','empty','missing_geometry'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_index_and_tile_files_match_python(case,backend,worker,tmp_path):
    catalogue,manifest=data(case)
    outputs=[]
    for choice in ['python',backend]:
        path=tmp_path/choice
        catalogue_tiles.write_web_catalogue(catalogue,manifest,path,backend=choice,rust_command=worker)
        outputs.append(snapshot(path))
    assert outputs[0]==outputs[1]


def test_native_clipping_without_python_geometry_or_artifact_writers(worker,monkeypatch,tmp_path):
    catalogue,manifest=data('island')
    catalogue_tiles.write_web_catalogue(catalogue,manifest,tmp_path/'python')
    expected=snapshot(tmp_path/'python')
    def forbidden(*a,**k): raise AssertionError('Python tile geometry or artifact writer executed')
    monkeypatch.setattr(catalogue_tiles,'_tile_features',forbidden)
    monkeypatch.setattr(catalogue_tiles,'shape',forbidden)
    monkeypatch.setattr(Path,'write_bytes',forbidden)
    monkeypatch.setattr(Path,'write_text',forbidden)
    catalogue_tiles.write_web_catalogue(catalogue,manifest,tmp_path/'rust',backend='rust',rust_command=worker)
    assert snapshot(tmp_path/'rust')==expected


def test_retains_previous_tile_generation_and_removes_older_files(worker,tmp_path):
    catalogue,manifest=data('line')
    for choice in ['python','rust']:
        root=tmp_path/choice
        for i in range(4):
            version=deepcopy(catalogue) if i < 2 else {'bbox':None,'features':[]}
            if i==1: version['features'][0]['properties']['name']='New'
            catalogue_tiles.write_web_catalogue(version,manifest,root,backend=choice,rust_command=worker)
            if choice=='python': (tmp_path/f'expected-{i}.json').write_text(json.dumps({k:v.hex() for k,v in snapshot(root).items()}))
            else: assert {k:v.hex() for k,v in snapshot(root).items()}==json.loads((tmp_path/f'expected-{i}.json').read_text())


def test_generated_clipping_geometries_match(worker,tmp_path):
    rng=random.Random(53)
    catalogue,manifest=data('line');catalogue['features']=[]
    for i in range(40):
        points=[[rng.uniform(-1,1),rng.uniform(-1,1)] for _ in range(3)]
        g={'type':'LineString','coordinates':points}
        catalogue['features'].append({'type':'Feature','id':f'line-{i}','properties':{'name':f'Flow {i}'},'geometry':g,'bbox':list(shape(g).bounds)})
    catalogue_tiles.write_web_catalogue(catalogue,manifest,tmp_path/'compare',backend='compare',rust_command=worker)


@pytest.mark.parametrize('failure',['hash','identity','response','timeout'])
def test_failed_tile_plan_preserves_published_generation(failure,worker,monkeypatch,tmp_path):
    catalogue,manifest=data('line');root=tmp_path/'site'
    catalogue_tiles.write_web_catalogue(catalogue,manifest,root)
    expected=snapshot(root)
    original=catalogue_tiles_rust._run
    def broken(command,flag,request,timeout,*,decoder):
        def corrupt(value):
            if failure=='hash': value['files'][0]['sha256']='bad'
            elif failure=='identity':value['index']['tiles'][0][2]='../escape.geojson'
            elif failure=='response':value={}
            else:raise ValueError('timeout after writing stage')
            return decoder(value)
        return original(command,flag,request,timeout,decoder=corrupt)
    monkeypatch.setattr(catalogue_tiles_rust,'_run',broken)
    with pytest.raises(ValueError):catalogue_tiles.write_web_catalogue(catalogue,manifest,root,backend='rust',rust_command=worker)
    assert snapshot(root)==expected
    assert not list(root.glob('.riverfahrplan-*'))
