"""Retained direct/side branch, underground and feature composition parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import pytest
from riverfahrplan import hydrology
from riverfahrplan.graph import build_graph
from riverfahrplan.osm import OsmNode,OsmWay,OsmRelation
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT,reference as frozen_reference
from test_direct_branches_rust import data as direct_data,CASES as DIRECT_CASES
from test_side_point_events_rust import side_data,TAGS
from test_canal_orientation_rust import data as canal_data,CASES as CANAL_CASES


def reference(data,identity,monkeypatch):
    captured=[];original=hydrology.attach_side_features
    def capture(*args,**kwargs):
        result=original(*args,**kwargs);captured.extend(deepcopy(args[2]));return result
    with monkeypatch.context() as patch:
        patch.setattr(hydrology,'attach_side_features',capture)
        model=hydrology.build_river_model(data,build_graph(data,identity),identity)
    return {'branches':[asdict(b) for b in captured],
        'suppressed_mouth_way_ids':model.metadata['suppressed_mouth_way_ids'],
        'incomplete_side_stream_paths':model.metadata.get('incomplete_side_stream_paths',[]),
        'underground_main_sections':model.metadata['underground_main_sections']}


def compare(source,identity,worker,osmium,monkeypatch):
    data=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=reference(data,identity,monkeypatch)
    def forbidden(*args,**kwargs):raise AssertionError('Python branch/feature/underground algorithm called')
    for target in ['riverfahrplan.hydrology._direct_branches_python','riverfahrplan.direct_branches.select_direct_branches',
        'riverfahrplan.hydrology.attach_side_features','riverfahrplan.hydrology._side_underground_sections_python',
        'riverfahrplan.hydrology._main_underground_sections_python','riverfahrplan.hydrology._branch_is_underground_python',
        'riverfahrplan.hydrology._long_underground_way_python','riverfahrplan.hydrology._long_underground_relation_section_python',
        'riverfahrplan.side_feature_assembly.native','riverfahrplan.passages.find_passages_python',
        'riverfahrplan.passages.project_way_events_python','riverfahrplan.crossings.find_crossings_python']:
        monkeypatch.setattr(target,forbidden)
    monkeypatch.setattr(hydrology.GEOD,'inv',forbidden)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data',identity,save_as='model')
        s.dataset_model_features('data','model',save_as='model')
        s.dataset_model_connections('data','model',save_as='model')
        s.dataset_model_transfers('data','model',save_as='model')
        s.dataset_model_side_networks('data','model',save_as='sides')
        events=s.get('sides',pointer='/events');sides=s.get('sides',pointer='/side_network_branches')
        result=s.dataset_model_branches('data','sides',save_as='branches')
        assert set(result)=={'retained'}
        for key,value in expected.items():assert s.get('branches',pointer='/'+key)==value,key
        assert s.get('branches',pointer='/events')==events
        assert s.get('sides',pointer='/side_network_branches')==sides
        with pytest.raises(ValueError,match='pointer'):s.get('sides',pointer='/branches')
        assert s.dataset_model_branches('data','branches',save_as='branches')==result
        assert s.get('branches',pointer='/branches')==expected['branches']
    return expected


@pytest.mark.parametrize('filename,identity',[
    ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
    ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),
    ('graph_contract_edges.json','R100')])
def test_reference_composition(filename,identity,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    compare(source,identity,worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',[c for c in DIRECT_CASES if c not in {'lost_segment','foreign_membership','mouth_incomplete'}])
def test_direct_branch_cases(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(direct_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q1',worker,osmium,monkeypatch)


@pytest.mark.parametrize('tags',TAGS)
@pytest.mark.parametrize('fork',[False,True])
def test_side_point_features(tags,fork,worker,osmium,tmp_path,monkeypatch):
    d=side_data(fork);d.nodes[11].tags=dict(tags)
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',CANAL_CASES)
def test_filtered_parent_contexts(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(canal_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q2',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['base','long_way','surface_way','culvert','covered','missing_middle',
    'duplicate_node','duplicate_members','reverse_member','missing_way','empty_members','side_stream',
    'anabranch','tributary','surface_relation','no_relation'])
def test_direct_underground_relation_components(case,worker,osmium,tmp_path,monkeypatch):
    from test_underground_flags_rust import data
    d,way,rel=data(case)
    d.nodes[100]=OsmNode(100,10.,50.999);d.nodes[102]=OsmNode(102,10.,51.001)
    d.ways[1000]=OsmWay(1000,[100,1,102],{'waterway':'river','name':'Main','wikidata':'QMAIN'})
    if rel is None:d.relations.clear()
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['main_full','main_partial','side_full','side_partial','child','culvert','covered','unicode'])
def test_underground_sections_and_children(case,worker,osmium,tmp_path,monkeypatch):
    d=side_data(True)
    d.ways[100].node_ids=[5,4,3]
    d.ways[101]=OsmWay(101,[3,2,1],dict(d.ways[100].tags))
    d.relations[900].members.append({'type':'way','ref':101,'role':'main_stream'})
    for wid,w in d.ways.items():
        if (case=='main_full' and wid in {100,101}) or (case=='main_partial' and wid==101) or (case=='side_full' and wid in {201,202,203,210,211}) or (case=='side_partial' and wid==202) or (case in {'child','culvert','covered','unicode'} and wid in {204,212}):
            w.tags['tunnel']={'culvert':'culvert','unicode':'\u2003YeS\u2003','covered':'no'}.get(case,'yes')
            if case=='covered':w.tags['covered']='yes'
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('direction',[-1,0,1])
def test_exact_underground_thresholds(direction,worker,osmium,tmp_path,monkeypatch):
    import math
    d=side_data();d.ways[204].tags['tunnel']='yes'
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    loaded=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    points=[loaded.nodes[n] for n in loaded.ways[204].node_ids]
    threshold=sum(abs(hydrology.GEOD.inv(a.lon,a.lat,b.lon,b.lat)[2]) for a,b in zip(points,points[1:]))/1000
    if direction:threshold=math.nextafter(threshold,math.inf*direction)
    monkeypatch.setattr(hydrology,'MIN_UNDERGROUND_KM',threshold)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['lake','hole','split_ring','global_member','between_vertices','relation_structure','shared_main'])
def test_side_polygon_and_structure_contexts(case,worker,osmium,tmp_path,monkeypatch):
    d=side_data(True)
    coordinates={300:(9.988,50.0005),301:(9.992,50.0005),302:(9.992,50.0025),303:(9.988,50.0025)}
    if case=='between_vertices':coordinates={300:(9.989,50.0014),301:(9.991,50.0014),302:(9.991,50.0016),303:(9.989,50.0016)}
    for n,(x,y) in coordinates.items():d.nodes[n]=OsmNode(n,x,y)
    d.ways[300]=OsmWay(300,[300,301,302,303,300],{'natural':'water','water':'pond','name':'Side lake'})
    if case in {'hole','split_ring','global_member'}:
        d.ways[300].tags={}
        members=[{'type':'way','ref':300,'role':'outer'}]
        if case=='hole':
            for n,(x,y) in {304:(9.989,50.001),305:(9.991,50.001),306:(9.991,50.002),307:(9.989,50.002)}.items():d.nodes[n]=OsmNode(n,x,y)
            d.ways[301]=OsmWay(301,[304,305,306,307,304],{})
            members.append({'type':'way','ref':301,'role':'inner'})
        elif case=='split_ring':
            d.ways[300].node_ids=[300,301,302];d.ways[301]=OsmWay(301,[302,303,300],{})
            members.append({'type':'way','ref':301,'role':'outer'})
        else:
            # Relation members globally suppress the separately tagged area.
            d.ways[300].tags={'natural':'water','water':'pond'}
        d.relations[300]=OsmRelation(300,{'type':'multipolygon','natural':'water','water':'lake','name':'Side lake'},members)
    if case=='relation_structure':d.relations[301]=OsmRelation(301,{'type':'waterway','waterway':'dam','name':'Structure relation'},[{'type':'way','ref':205}])
    if case=='shared_main':d.ways[205].node_ids=[2,11,10]
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['empty','direct','single_inner','self_return','no_path','cycle','self_loop',
    'unrelated_cycle','reverse','unequal','incoming_order','several_ports','limit16','limit17','inner80','inner81','isolated'])
def test_topology_composition(case,worker,osmium,tmp_path,monkeypatch):
    from test_model_side_networks_rust import topology_data
    source=pbf_fixtures.make_pbf(topology_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('seed',range(20))
def test_generated_branch_composition(seed,worker,osmium,tmp_path,monkeypatch):
    from test_model_side_networks_rust import topology_data
    import random
    rng=random.Random(seed);d=topology_data('empty');nodes=[1,2,3,*range(10,16)]
    for n in nodes:d.nodes[n]=OsmNode(n,10+rng.random()*.01,51+rng.random()*.01)
    edges=[(a,b) for a in nodes for b in nodes if a!=b and rng.random()<.18]
    for wid,(a,b) in zip(rng.sample(range(1000,10000),len(edges)),edges):
        d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side','tunnel':rng.choice(['yes','no','culvert'])})
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('failure',['replace','missing_dataset','missing_model','schema','ordering','sum','minimum','collision','bad_state','missing_sides','missing_features'])
def test_errors_preserve_existing_handles(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(side_data(True).to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data','QTEST',save_as='prefix')
        s.dataset_model_features('data','prefix',save_as='features')
        s.dataset_model_connections('data','features',save_as='model')
        s.dataset_model_transfers('data','model',save_as='model')
        s.dataset_model_side_networks('data','model',save_as='sides')
        s.dataset_model_branches('data','sides',save_as='branches')
        before=s.get('branches',pointer='/branches')
        if failure=='replace':s.import_pbf('data',[source],osmium_command=osmium)
        model='features' if failure=='missing_sides' else 'sides'
        if failure=='missing_features':
            s.dataset_model_transfers('data','prefix',save_as='raw')
            s.dataset_model_side_networks('data','raw',save_as='raw');model='raw'
        if failure=='bad_state':s.put('bad',{'schema_version':1,'dataset_snapshot':s.get('sides',pointer='/dataset_snapshot')});model='bad'
        original=s.operation;captured=[]
        s.operation=lambda operation,**kwargs:captured.append(operation)
        s.dataset_model_branches('data',model,save_as='branches');s.operation=original
        operation=captured[0];configuration=operation['configuration']
        if failure=='missing_dataset':operation['key']='missing'
        if failure=='missing_model':operation['model_key']='missing'
        if failure=='collision':operation['save_as']='data'
        if failure=='schema':configuration['schema_version']=0
        if failure=='ordering':configuration['ordering']='wrong'
        if failure=='sum':configuration['sum_mode']='wrong'
        if failure=='minimum':configuration['minimum_km']=-1.
        with pytest.raises(ValueError):s.operation(operation)
        assert s.get('branches',pointer='/branches')==before


@pytest.mark.parametrize('feature',['structure','polygon','crossing'])
def test_revisited_node_keeps_original_geometry_route(feature,worker,osmium,tmp_path,monkeypatch):
    d=direct_data('repeated_nonadjacent')
    if feature=='structure':d.ways[300]=OsmWay(300,[10,11,12],{'waterway':'dam','name':'Repeated-route dam'})
    else:
        for n,(x,y) in {300:(9.992,50.0015),301:(9.998,50.0015),302:(9.998,50.0035),303:(9.992,50.0035)}.items():d.nodes[n]=OsmNode(n,x,y)
        if feature=='polygon':d.ways[300]=OsmWay(300,[300,301,302,303,300],{'natural':'water','water':'lake','name':'Repeated-route lake'})
        else:d.ways[300]=OsmWay(300,[300,302],{'highway':'service','bridge':'yes','name':'Repeated-route bridge'})
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q1',worker,osmium,monkeypatch)
