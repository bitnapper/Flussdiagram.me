"""Native directed endpoint and terminal assignment composition."""
from dataclasses import asdict
import json
import pytest

from riverfahrplan import hydrology
from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.stem_rust import stem_positions
from riverfahrplan.sources import find_source_waterbody
from riverfahrplan.terminal_connections import returning_waterway_context
from riverfahrplan.water_features import waterway_relation_index
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT
from test_endpoint_connections_rust import case_data
from test_terminal_connections import dataset as terminal_data
from test_terminal_water_veto_rust import data as veto_data


def reference(data,identity,mapping):
    graph=build_graph(data,identity);main,_,path=select_main_path(graph);index=waterway_relation_index(data)
    context,_=returning_waterway_context(data,graph,main,path,index)
    path,_=stem_positions(main,path,context)
    source,_=find_source_waterbody(data,graph,path)
    mouth=hydrology._find_mouth_receiver(data,graph,path,index)
    donor=None
    if context:
        parents=context.get('all_parent_way_ids',context['way_ids'])
        mouth=hydrology.terminal_context_receiver_python(data,path,context,parents,'mouth')
        if source is None:donor=hydrology.terminal_context_receiver_python(data,path,context,parents,'source')
    continuation=hydrology._find_source_continuation_python(data,graph,path,index,mapping)
    return {k:asdict(v) if v else None for k,v in {
        'mouth_receiver':mouth,'source_continuation_candidate':continuation,'terminal_source_donor':donor}.items()}


def compare(source,identity,mapping,worker,osmium,monkeypatch,features=False):
    data=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS);expected=reference(data,identity,mapping)
    def forbidden(*args,**kwargs):raise AssertionError('Python endpoint adapter or algorithm called')
    for target in ['riverfahrplan.endpoint_connections.select_connection','riverfahrplan.terminal_context.assign_context',
        'riverfahrplan.hydrology._find_mouth_receiver','riverfahrplan.hydrology._find_mouth_connection_python',
        'riverfahrplan.hydrology._find_source_continuation_python','riverfahrplan.hydrology.terminal_context_receiver_python']:
        monkeypatch.setattr(target,forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data',identity,save_as='prefix')
        if features:session.dataset_model_features('data','prefix',save_as='prefix')
        result=session.dataset_model_connections('data','prefix',save_as='connections',way_river_ids=mapping)
        assert set(result)=={'retained'}
        for key,value in expected.items():assert session.get('connections',pointer='/'+key)==value,key
        assert session.dataset_model_connections('data','connections',save_as='connections',way_river_ids=mapping)==result
        with pytest.raises(ValueError,match='pointer'):session.get('prefix',pointer='/mouth_receiver')
        for key,value in expected.items():assert session.get('connections',pointer='/'+key)==value


@pytest.mark.parametrize('filename,identity',[
 ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
 ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_composed_reference_endpoints(filename,identity,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    compare(source,identity,None,worker,osmium,monkeypatch,features=True)


@pytest.mark.parametrize('case',['base','none','mouth_start','mouth_end','source_start','source_interior','source_repeated',
    'one_node','pressure','pressure_competitor','other_external','source_competitor','repeated_mouth','right_bank',
    'collinear','missing_downstream','relation','relation_match','relation_qid','relation_name','relation_numeric',
    'empty_metadata','way_name_priority','way_kind_priority','way_id_map','empty_id_map','no_wikidata',
    'coastline','water_area','unknown_linear','fallback_relation','fallback_order','string_member','null_member',
    'same_id','large_id','unnamed','empty_relation_type','non_way_member'])
def test_composed_endpoint_ranking_direction_and_provenance(case,worker,osmium,tmp_path,monkeypatch):
    data,_,_,_,mapping=case_data(case)
    if case=='large_id':
        way=data.ways.pop(1<<60);way.osm_id=9007199254740993;data.ways[way.osm_id]=way
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',mapping,worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['normal','reversed','base','boundary','multiple_parents','incomplete_parent'])
def test_composed_parent_assignment_and_standing_water_priority(case,worker,osmium,tmp_path,monkeypatch):
    data=terminal_data(reverse=case=='reversed') if case in {'normal','reversed'} else veto_data(case)
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q1',None,worker,osmium,monkeypatch)


@pytest.mark.parametrize('failure',['replace','unknown_dataset','unknown_model','schema','collision','bad_state'])
def test_endpoint_composition_errors_preserve_previous_state(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(terminal_data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data','Q1',save_as='prefix')
        session.dataset_model_connections('data','prefix',save_as='connected')
        before=session.get('connected',pointer='/mouth_receiver')
        if failure=='replace':session.import_pbf('data',[source],osmium_command=osmium)
        model='prefix'
        if failure=='bad_state':
            snapshot=session.get('prefix',pointer='/dataset_snapshot')
            session.put('bad',{'schema_version':1,'dataset_snapshot':snapshot});model='bad'
        operation={'op':'dataset_model_connections','key':'missing' if failure=='unknown_dataset' else 'data',
            'model_key':'missing' if failure=='unknown_model' else model,'save_as':'data' if failure=='collision' else 'connected',
            'configuration':{'schema_version':76 if failure=='schema' else 77,'way_river_ids':[]}}
        with pytest.raises(ValueError):session.operation(operation)
        assert session.get('connected',pointer='/mouth_receiver')==before
        assert session.stats()['retained_datasets']==1
