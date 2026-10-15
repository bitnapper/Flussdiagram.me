"""Native composed model prefix; Python only passes paths and rule config."""
from dataclasses import asdict
import json
import random

import pytest

from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.graph_rust import geodesic_runtime_contract
from riverfahrplan.main_path_rust import id_order_contract
from riverfahrplan.path_events import main_path_events,feature_rules
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.sources import find_source_waterbody,find_mouth_waterbody
from riverfahrplan.stem_rust import stem_positions
from riverfahrplan.terminal_connections import returning_waterway_context
from riverfahrplan.water_features import waterway_relation_index
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmWay
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT
from test_terminal_connections import dataset as terminal_dataset
from test_terminal_water_veto_rust import data as veto_dataset


def receiver(value):
    if value is None:return None
    return {k:v for k,v in asdict(value).items() if k in {'object_type','osm_id','name','kind','bank','wikidata_id'}}


def reference(dataset,identity):
    result=build_graph(dataset,identity)
    main,_,path=select_main_path(result)
    context,diagnostics=returning_waterway_context(dataset,result,main,path,waterway_relation_index(dataset))
    path,distances=stem_positions(main,path,context)
    source,candidates=find_source_waterbody(dataset,result,path)
    events=main_path_events(dataset,path,distances)
    if context:
        context={**context,'way_ids':sorted(context['way_ids']),'all_parent_way_ids':sorted(context['all_parent_way_ids'])}
    return {'terminal_context':context,'terminal_diagnostics':diagnostics,
        'positions':{'schema_version':1,'path_node_ids':path,'distances_m':list(distances.values())},
        'events':[{k:v for k,v in asdict(e).items() if k in {'node_id','km','kind','label'}} for e in events.values()],
        'source_waterbody':receiver(source),'source_waterbody_candidates':[receiver(c) for c in candidates],
        'mouth_waterbody':receiver(find_mouth_waterbody(dataset,path[0]))}


def compare_native(source,identity,worker,osmium,monkeypatch):
    dataset=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=reference(dataset,identity)
    def forbidden(*args,**kwargs):raise AssertionError('Python model algorithm called')
    # No adapter may package graph, terminal, distance, point or area requests.
    for target in ['riverfahrplan.graph.build_graph','riverfahrplan.graph.select_main_path',
        'riverfahrplan.main_path_rust.select_main_path_rust','riverfahrplan.stem_rust.terminal_context_rust',
        'riverfahrplan.stem_rust.stem_positions','riverfahrplan.terminal_connections.returning_waterway_context',
        'riverfahrplan.sources.find_mouth_waterbody_python','riverfahrplan.sources.find_source_waterbody_python',
        'riverfahrplan.path_events.main_path_events_python']:
        monkeypatch.setattr(target,forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('dataset',[source],osmium_command=osmium)
        pid=session.stats()['pid']
        result=session.dataset_model_start('dataset',identity,save_as='model')
        assert set(result)=={'retained'} and result['retained']['key']=='model'
        for key,value in expected.items():
            assert session.get('model',pointer='/'+key)==value,key
        assert session.get('model',pointer='/river_id')==identity
        assert session.stats()['pid']==pid and session.stats()['retained_values']==1
        with pytest.raises(ValueError,match='pointer'):session.get('model',pointer='/missing')
        # Repeated model calculation shares the original native dataset/process.
        assert session.dataset_model_start('dataset',identity,save_as='model')==result
        assert session.stats()['retained_datasets']==1
        for key,value in expected.items():assert session.get('model',pointer='/'+key)==value


@pytest.mark.parametrize('filename,identity',[
 ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
 ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_fixture_pbf_model_prefix(filename,identity,worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    compare_native(path,identity,worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['normal','reverse','contact','incomplete','direction','overlap','conflict',
    'none','base','flowing_area','missing_ring','boundary','incomplete_parent','multiple_parents'])
def test_parent_proof_orientation_and_standing_area_veto(case,worker,osmium,tmp_path,monkeypatch):
    if case in {'normal','reverse','contact','incomplete','direction','overlap','conflict'}:
        data=terminal_dataset(reverse=case=='reverse')
        if case=='contact':data.ways[20].node_ids=[4,1,2,6,3,5]
        if case=='incomplete':data.ways[20].node_ids=[1,6,3,5]
        if case=='direction':data.ways[20].node_ids=[4,1,6,3,6,1,5]
        if case=='overlap':data.relations[200].members.append({'type':'way','ref':10})
        if case=='conflict':data.ways[20].tags['wikidata']='QOTHER'
    else:data=veto_dataset(case)
    path=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare_native(path,'Q1',worker,osmium,monkeypatch)


@pytest.mark.parametrize('seed',[47332,9118,371])
def test_native_parent_route_with_large_colliding_way_ids(seed,worker,osmium,tmp_path,monkeypatch):
    data=terminal_dataset();del data.ways[20];rng=random.Random(seed)
    pairs=[(4,1),(1,6),(6,3),(1,7),(7,3),(3,5)];rng.shuffle(pairs)
    ids=[9007199254740993+128*n for n in range(len(pairs))]
    for wid,pair in zip(ids,pairs):data.ways[wid]=OsmWay(wid,list(pair),{'waterway':'river','wikidata':'Q2'})
    rng.shuffle(ids);data.relations[200].members=[{'type':'way','ref':wid} for wid in ids]
    path=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare_native(path,'Q1',worker,osmium,monkeypatch)


@pytest.mark.parametrize('failure',['schema','policy','sum','rules','unknown','collision'])
def test_failed_model_start_keeps_prior_state(worker,osmium,tmp_path,failure):
    source=pbf_fixtures.make_pbf(terminal_dataset().to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data','Q1',save_as='model')
        before=session.get('model',pointer='/positions')
        config={'schema_version':75,'river_id':'Q1','geodesic_runtime':geodesic_runtime_contract(),
            'ordering':id_order_contract(),'sum_mode':'plain','feature_specs':feature_rules()}
        if failure=='schema':config['schema_version']=74
        if failure=='policy':config['ordering']='unspecified'
        if failure=='sum':config['sum_mode']='unspecified'
        if failure=='rules':config['feature_specs']=None
        operation={'op':'dataset_model_start','key':'unknown' if failure=='unknown' else 'data',
            'configuration':config,'save_as':'data' if failure=='collision' else 'model'}
        with pytest.raises(ValueError):session.operation(operation)
        assert session.get('model',pointer='/positions')==before
        assert session.stats()['retained_datasets']==1


def test_retained_component_pointer_escapes_errors_and_root(worker):
    with RustWorkerSession(worker) as session:
        value={'a/b':{'~key':[None,{'東京':'🦕'}]}}
        session.put('value',value)
        assert session.get('value',pointer='/a~1b/~0key/1/東京')=='🦕'
        assert session.get('value',pointer='/a~1b/~0key/0') is None
        assert session.get('value')==value
        for pointer in ['missing','/a~1b/~0key/999','/a~1b/~0key/-1']:
            with pytest.raises(ValueError,match='pointer'):session.get('value',pointer=pointer)
        assert session.get('value')==value
