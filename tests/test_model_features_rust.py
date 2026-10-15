"""Passages and projected events compose inside the retained native worker."""
from dataclasses import asdict
import json
import pytest

from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.stem_rust import stem_positions
from riverfahrplan.terminal_connections import returning_waterway_context
from riverfahrplan.water_features import waterway_relation_index
from riverfahrplan.sources import find_source_waterbody
from riverfahrplan.path_events import main_path_events
from riverfahrplan.network_projection import project_network_node_features_python
from riverfahrplan.passages import find_passages_python,project_way_events_python,snap_dams_to_passage_boundaries_python
from riverfahrplan.crossings import find_crossings_python
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmWay
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT
from test_passage_polygons_rust import case_data
from test_crossings_rust import synthetic as crossing_data
from test_structure_events_rust import synthetic as structure_data
from test_network_projection_rust import synthetic as projection_data


def reference(data,identity):
    graph=build_graph(data,identity);main,_,path=select_main_path(graph)
    context,_=returning_waterway_context(data,graph,main,path,waterway_relation_index(data))
    path,distances=stem_positions(main,path,context)
    source,_=find_source_waterbody(data,graph,path)
    passages=find_passages_python(data,path,distances,source)
    events=main_path_events(data,path,distances)
    audit=[]
    projected=project_network_node_features_python(data,graph,path,distances,events,audit=audit)
    projected.extend(project_way_events_python(data,path,distances,events,passages))
    projected.extend(find_crossings_python(data,path,distances,graph.main_way_ids))
    snap_dams_to_passage_boundaries_python(projected,passages)
    return {'passages':[asdict(p) for p in passages],'projected_events':[asdict(e) for e in projected],
        'network_projection_audit':audit}


def compare(source,identity,worker,osmium,monkeypatch):
    data=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS);expected=reference(data,identity)
    def forbidden(*args,**kwargs):raise AssertionError('Python feature/geometry adapter called')
    for target in ['riverfahrplan.passage_nodes.find_passages','riverfahrplan.passage_polygons.polygon_passage',
        'riverfahrplan.network_projection.project_network_node_features','riverfahrplan.structure_events.project_events',
        'riverfahrplan.crossings.find_crossings','riverfahrplan.dam_boundaries.snap_dams',
        'riverfahrplan.passages.find_passages_python','riverfahrplan.passages._relation_polygon']:
        monkeypatch.setattr(target,forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data',identity,save_as='prefix')
        before=session.get('prefix',pointer='/positions')
        result=session.dataset_model_features('data','prefix',save_as='features')
        assert set(result)=={'retained'}
        for key,value in expected.items():assert session.get('features',pointer='/'+key)==value,key
        assert session.get('prefix',pointer='/positions')==before
        with pytest.raises(ValueError,match='pointer'):session.get('prefix',pointer='/passages')
        assert session.dataset_model_features('data','features',save_as='features')==result
        for key,value in expected.items():assert session.get('features',pointer='/'+key)==value
        assert session.stats()['retained_values']==2


@pytest.mark.parametrize('filename,identity',[
 ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
 ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_reference_pbf_features(filename,identity,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    compare(source,identity,worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['square','between_vertices','boundary','relation','hole','inner_boundary',
    'split_outer','split_inner','multi_outer','overlap_outer','duplicate_outer','duplicate_inner',
    'missing_member','nested_member','unknown_role','empty_role','inner_only','incomplete_inner',
    'empty_inner','invalid_way','invalid_relation','degenerate','missing_node','rapids_area','large_ids'])
def test_pbf_polygon_passage_composition(case,worker,osmium,tmp_path,monkeypatch):
    data,path,_,kind,obj=case_data(case)
    if kind=='relation':obj.tags['type']='multipolygon'
    if case=='large_ids':
        data.ways.pop(1<<60);obj.osm_id=9007199254740993;data.ways[obj.osm_id]=obj
    data.ways[9000]=OsmWay(9000,list(reversed(path)),{'waterway':'river','wikidata':'QTEST'})
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('kind',['base','culvert','bridge','no_bridge','aqueduct'])
def test_pbf_crossing_composition(kind,worker,osmium,tmp_path,monkeypatch):
    data,*_=crossing_data()
    if kind=='culvert':data.ways[21].tags['tunnel']='\u2003CuLvErT\u0085'
    if kind=='bridge':data.ways[20].tags={'bridge':'yes','highway':'road'}
    if kind=='no_bridge':data.ways[21].tags['bridge']='no'
    if kind=='aqueduct':data.ways[21].tags['waterway']='canal'
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('kind',['base','shared_node','relation_member','direct_node','replaced_member','no_waterbody'])
def test_pbf_structure_and_dam_boundaries(kind,worker,osmium,tmp_path,monkeypatch):
    data,*_=structure_data()
    if kind=='shared_node':data.nodes[2].tags={'waterway':'weir'}
    if kind=='relation_member':data.relations[800].members.append({'type':'way','ref':502})
    if kind=='direct_node':data.relations[800].members=[{'type':'node','ref':3}]
    if kind=='replaced_member':data.ways[500].node_ids=[12,13]
    if kind=='no_waterbody':del data.ways[600]
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('kind',['base','duplicate','way_member','no_name'])
def test_pbf_network_projection_and_audit(kind,worker,osmium,tmp_path,monkeypatch):
    data,*_=projection_data()
    if kind=='duplicate':data.relations[100].members*=2
    if kind=='way_member':
        data.ways[50]=OsmWay(50,[2,50],{'waterway':'stream'})
        data.relations[100].members.append({'type':'way','ref':50,'role':'side_stream'})
    if kind=='no_name':data.nodes[50].tags.pop('name')
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('change',['replace','drop_reimport','other_dataset','bad_model'])
def test_retained_dataset_snapshot_and_state_errors(change,worker,osmium,tmp_path):
    data,*_=projection_data();source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('data',[source],osmium_command=osmium)
        session.dataset_model_start('data','QTEST',save_as='prefix')
        before=session.get('prefix',pointer='/positions')
        key='data';model='prefix'
        if change=='drop_reimport':session.drop('data')
        if change in {'replace','drop_reimport'}:session.import_pbf('data',[source],osmium_command=osmium)
        if change=='other_dataset':
            session.import_pbf('other',[source],osmium_command=osmium);key='other'
        if change=='bad_model':
            snapshot=session.get('prefix',pointer='/dataset_snapshot')
            session.put('bad',{'schema_version':1,'dataset_snapshot':snapshot});model='bad'
        with pytest.raises(ValueError):session.dataset_model_features(key,model,save_as='output')
        with pytest.raises(ValueError,match='unknown retained'):session.get('output')
        assert session.get('prefix',pointer='/positions')==before
        session.dataset_model_start(key,'QTEST',save_as='new_prefix')
        session.dataset_model_features(key,'new_prefix',save_as='output')
        assert session.get('output',pointer='/positions')==before
