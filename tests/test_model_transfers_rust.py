"""Transfers composed inside the retained worker without Python graph preparation."""
from dataclasses import asdict
import json
import pytest
from riverfahrplan.graph import build_graph, select_main_path
from riverfahrplan.stem_rust import stem_positions
from riverfahrplan.transfers import find_transfers
from riverfahrplan.model import RiverBranch
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, ROOT
from test_transfers_rust import data

CASES=['base','reverse','missing_inner','duplicate_nodes','duplicate_members','no_name','same_name',
       'empty_tags','destination_fill','destination_different','external_way_only','pressure_external',
       'pressure_transfer','wrong_relation_type','waterway_key_only','returning','through_contact',
       'cycle','competing_external','external_target_rank','two_components',
       'tied_routes','tied_routes_reversed_members','bulk_exclusion','name_fallback_collision']

@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('identity',['QSOURCE','QTARGET'])
def test_held_transfers_match_python(case,identity,worker,osmium,tmp_path,monkeypatch):
    original=data(case)
    if case.startswith('tied_routes'):
        node=original.nodes[10]
        original.nodes[40]=OsmNode(40,node.lon,node.lat)
        original.ways[216]=OsmWay(216,[2,40,20],dict(original.ways[200].tags))
        original.relations[902].members.append({'type':'way','ref':216})
        if case.endswith('reversed_members'):original.relations[902].members.reverse()
    if case=='name_fallback_collision':
        original.relations[900].tags.pop('name')
        original.ways[100].node_ids=[3,2]
        original.ways[100].tags['name']='First'
        original.ways[132]=OsmWay(132,[2,1],dict(original.ways[100].tags,name='Second'))
        original.relations[900].members.insert(0,{'type':'way','ref':132,'role':'main_stream'})
    if case=='bulk_exclusion':
        original.relations[902].members.extend({'type':'way','ref':100} for _ in range(5))
        for i in range(25):
            wid=1000+i*32
            original.ways[wid]=OsmWay(wid,[2,10,20],dict(original.ways[200].tags))
            original.relations[902].members.append({'type':'way','ref':wid})
    source=pbf_fixtures.make_pbf(original.to_overpass_json(),tmp_path/'input.pbf',osmium)
    loaded=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    graph=build_graph(loaded,identity); main,_,path=select_main_path(graph)
    path,distances=stem_positions(main,path,None)
    name=identity
    for relation in loaded.relations.values():
        if relation.tags.get('wikidata')==identity or f'R{relation.osm_id}'==identity:
            name=relation.tags.get('name',name);break
    if name==identity:
        for way_id in graph.main_way_ids:
            if loaded.ways[way_id].tags.get('name'):
                name=loaded.ways[way_id].tags['name'];break
    expected,ways=find_transfers(loaded,graph,path,distances,name)
    def forbidden(*args,**kwargs):raise AssertionError('Python transfer preparation called')
    for target in ['riverfahrplan.transfers.find_transfers_python','riverfahrplan.transfers._relation_graph',
                   'riverfahrplan.transfers_rust.detect_transfers']:
        monkeypatch.setattr(target,forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data',identity,save_as='prefix')
        result=session.dataset_model_transfers('data','prefix',save_as='transfers')
        assert set(result)=={'retained'}
        actual=[asdict(RiverBranch(**b)) for b in session.get('transfers',pointer='/transfer_branches')]
        assert actual==[asdict(b) for b in expected]
        assert session.get('transfers',pointer='/transfer_way_ids')==sorted(ways)
        assert session.get('transfers',pointer='/river_name')==name
        with pytest.raises(ValueError,match='pointer'):session.get('prefix',pointer='/transfer_branches')
        assert session.dataset_model_transfers('data','transfers',save_as='transfers')==result
        assert session.get('transfers',pointer='/transfer_way_ids')==sorted(ways)

@pytest.mark.parametrize('failure',['replace','missing_model','schema','ordering','collision','bad_state'])
def test_held_transfers_preserve_state_on_error(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data','QSOURCE',save_as='prefix')
        session.dataset_model_transfers('data','prefix',save_as='transfers')
        before=session.get('transfers',pointer='/transfer_branches')
        if failure=='replace':session.import_pbf('data',[source],osmium_command=osmium)
        model='prefix'
        if failure=='bad_state':
            session.put('bad',{'schema_version':1,'dataset_snapshot':session.get('prefix',pointer='/dataset_snapshot')});model='bad'
        operation={'op':'dataset_model_transfers','key':'data',
            'model_key':'missing' if failure=='missing_model' else model,
            'save_as':'data' if failure=='collision' else 'transfers',
            'configuration':{'schema_version':0 if failure=='schema' else 78,
                'ordering':'wrong' if failure=='ordering' else 'cpython_64_networkx_filtered_v1','sum_mode':'plain'}}
        with pytest.raises(ValueError):session.operation(operation)
        assert session.get('transfers',pointer='/transfer_branches')==before

@pytest.mark.parametrize('filename,identity',[
    ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),
    ('multiway_side_stream.json','R901'),('rhumekanal_terminal_connections.json','Q141637948'),
    ('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_transfers_follow_features_and_endpoints(filename,identity,worker,osmium,tmp_path,monkeypatch):
    from riverfahrplan.terminal_connections import returning_waterway_context
    from riverfahrplan.water_features import waterway_relation_index
    source=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    loaded=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    graph=build_graph(loaded,identity);main,_,path=select_main_path(graph)
    context,_=returning_waterway_context(loaded,graph,main,path,waterway_relation_index(loaded))
    path,distances=stem_positions(main,path,context)
    name=identity
    for relation in loaded.relations.values():
        if relation.tags.get('wikidata')==identity or f'R{relation.osm_id}'==identity:
            name=relation.tags.get('name',name);break
    if name==identity:
        for way_id in graph.main_way_ids:
            if loaded.ways[way_id].tags.get('name'):
                name=loaded.ways[way_id].tags['name'];break
    expected,ways=find_transfers(loaded,graph,path,distances,name)
    def forbidden(*args,**kwargs):raise AssertionError('Python transfer composition called')
    monkeypatch.setattr('riverfahrplan.transfers_rust.detect_transfers',forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data',identity,save_as='model')
        session.dataset_model_features('data','model',save_as='model')
        session.dataset_model_connections('data','model',save_as='model')
        events=session.get('model',pointer='/events')
        mouth=session.get('model',pointer='/mouth_receiver')
        session.dataset_model_transfers('data','model',save_as='transfers')
        assert [asdict(RiverBranch(**b)) for b in session.get('transfers',pointer='/transfer_branches')]==[asdict(b) for b in expected]
        assert session.get('transfers',pointer='/transfer_way_ids')==sorted(ways)
        assert session.get('transfers',pointer='/events')==events
        assert session.get('transfers',pointer='/mouth_receiver')==mouth
