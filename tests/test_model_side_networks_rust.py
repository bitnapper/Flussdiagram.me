"""Whole side-network composition from retained PBF and model handles."""
from dataclasses import asdict
import json
import pytest
from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.stem_rust import stem_positions
from riverfahrplan.water_features import waterway_relation_index
from riverfahrplan.terminal_connections import returning_waterway_context,orient_proven_returning_canals
from riverfahrplan.transfers import find_transfers
from riverfahrplan.side_networks import find_side_networks,_non_main_waterway_graph
from riverfahrplan.model import RiverBranch
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT
from test_canal_orientation_rust import data as canal_data,CASES as CANAL_CASES
from test_side_paths_rust import graph_case


def reference(data,identity):
    result=build_graph(data,identity);main,_,path=select_main_path(result)
    index=waterway_relation_index(data)
    context,_=returning_waterway_context(data,result,main,path,index)
    path,distances=stem_positions(main,path,context)
    name=identity
    for r in data.relations.values():
        if r.tags.get('wikidata')==identity or f'R{r.osm_id}'==identity:
            name=r.tags.get('name',name);break
    if name==identity:
        for wid in result.main_way_ids:
            if data.ways[wid].tags.get('name'):name=data.ways[wid].tags['name'];break
    _,transfers=find_transfers(data,result,path,distances,name)
    excluded=transfers | set(context.get('all_parent_way_ids',context['way_ids']) if context else ())
    expected=find_side_networks(data,result,path,distances,name,excluded,index)
    graph=_non_main_waterway_graph(data,result,excluded)
    orient_proven_returning_canals(data,result,path,graph,index)
    audit={'node_order':list(graph),'edges':[{'a':a,'b':b,'length_m':v['length_m'],'way_ids':sorted(v['way_ids'])} for a,b,v in graph.edges(data=True)],
        'adjacency':[{'node':n,'successors':list(graph[n]),'predecessors':list(graph.predecessors(n))} for n in graph]}
    return expected,audit


def compare(source,identity,worker,osmium,monkeypatch,features=False):
    loaded=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    (expected,ways,diagnostics),audit=reference(loaded,identity)
    def forbidden(*args,**kwargs):raise AssertionError('Python side-network composition called')
    for target in ['riverfahrplan.side_networks.find_side_networks','riverfahrplan.side_networks._non_main_waterway_graph_python',
        'riverfahrplan.side_networks._directed_side_paths_python','riverfahrplan.side_networks._group_overlapping_paths_python',
        'riverfahrplan.side_networks.side_network_metadata_python','riverfahrplan.side_networks.side_network_routes_python',
        'riverfahrplan.terminal_connections._orient_proven_returning_canals_python',
        'riverfahrplan.terminal_connections._returning_waterway_context_python']:
        monkeypatch.setattr(target,forbidden)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data',identity,save_as='prefix')
        if features:
            s.dataset_model_features('data','prefix',save_as='prefix')
            s.dataset_model_connections('data','prefix',save_as='prefix')
        s.dataset_model_transfers('data','prefix',save_as='transfers')
        events=s.get('transfers',pointer='/events')
        result=s.dataset_model_side_networks('data','transfers',save_as='sides')
        assert set(result)=={'retained'}
        assert s.get('sides',pointer='/side_network_graph')==audit
        actual=[asdict(RiverBranch(**b)) for b in s.get('sides',pointer='/side_network_branches')]
        assert actual==[asdict(b) for b in expected]
        assert s.get('sides',pointer='/side_stream_way_ids')==sorted(ways)
        assert s.get('sides',pointer='/unresolved_side_stream_components')==diagnostics
        assert s.get('sides',pointer='/events')==events
        with pytest.raises(ValueError,match='pointer'):s.get('transfers',pointer='/side_network_branches')
        assert s.dataset_model_side_networks('data','sides',save_as='sides')==result
        assert s.get('sides',pointer='/side_network_graph')==audit


@pytest.mark.parametrize('filename,identity',[
    ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
    ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),
    ('graph_contract_edges.json','R100')])
def test_reference_composition(filename,identity,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    compare(source,identity,worker,osmium,monkeypatch,features=True)


@pytest.mark.parametrize('case',CANAL_CASES)
def test_canal_orientation_is_composed(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(canal_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q2',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['correct','reverse','all_reverse','incomplete_parent','uncertain_parent','colocated'])
def test_parent_ways_remain_excluded(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(canal_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q1',worker,osmium,monkeypatch)


def topology_data(case):
    g,_=graph_case(case)
    d=OsmDataset()
    for n in set(g)|{1,2,3}:d.nodes[n]=OsmNode(n,10+n*0.00001,51+n*0.00002)
    d.ways[999999]=OsmWay(999999,[3,2,1],{'waterway':'river','name':'Main','wikidata':'QMAIN'})
    for a,b,attrs in g.edges(data=True):
        for wid in attrs['way_ids']:d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side'})
    return d


@pytest.mark.parametrize('case',['empty','direct','single_inner','self_return','no_path','cycle','self_loop',
    'unrelated_cycle','reverse','unequal','incoming_order','several_ports','limit16','limit17','inner80','inner81','isolated'])
def test_paths_groups_routes_and_diagnostics(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(topology_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['anonymous','relation','fish_pass','same_name','large_ids'])
def test_metadata_and_publication(case,worker,osmium,tmp_path,monkeypatch):
    d=topology_data('several_ports')
    if case=='anonymous':
        for w in d.ways.values():
            if w.osm_id!=999999:w.tags.pop('name',None)
    if case=='relation':d.relations[900]=OsmRelation(900,{'type':'waterway','waterway':'stream','name':'Named branch','wikidata':'QSIDE'},[{'type':'way','ref':w} for w in d.ways if w!=999999])
    if case=='fish_pass':
        for w in d.ways.values():
            if w.osm_id!=999999:w.tags['waterway']='fish_pass'
    if case=='same_name':
        for w in d.ways.values():
            if w.osm_id!=999999:w.tags['name']='Main'
    if case=='large_ids':
        for wid in list(d.ways):
            if wid!=999999:
                w=d.ways.pop(wid);w.osm_id+=9007199254740993;d.ways[w.osm_id]=w
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('failure',['replace','missing_dataset','missing_model','schema','ordering','sum','collision','bad_state','missing_transfers'])
def test_errors_preserve_existing_handles(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(canal_data('correct').to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data','Q2',save_as='prefix')
        s.dataset_model_transfers('data','prefix',save_as='transfers')
        s.dataset_model_side_networks('data','transfers',save_as='sides')
        before=s.get('sides',pointer='/side_network_branches')
        if failure=='replace':s.import_pbf('data',[source],osmium_command=osmium)
        model='prefix' if failure=='missing_transfers' else 'transfers'
        if failure=='bad_state':s.put('bad',{'schema_version':1,'dataset_snapshot':s.get('transfers',pointer='/dataset_snapshot')});model='bad'
        operation={'op':'dataset_model_side_networks','key':'missing' if failure=='missing_dataset' else 'data',
            'model_key':'missing' if failure=='missing_model' else model,'save_as':'data' if failure=='collision' else 'sides',
            'configuration':{'schema_version':0 if failure=='schema' else 79,
                'ordering':'wrong' if failure=='ordering' else 'cpython_64_networkx_filtered_v1','sum_mode':'wrong' if failure=='sum' else 'plain'}}
        with pytest.raises(ValueError):s.operation(operation)
        assert s.get('sides',pointer='/side_network_branches')==before

@pytest.mark.parametrize('case',['two_canals','equal_alternatives','zero_weight'])
def test_ordering_and_replayed_graph_edits(case,worker,osmium,tmp_path,monkeypatch):
    if case=='two_canals':
        d=canal_data('reverse')
        d.nodes[8]=OsmNode(8,10.012,51.012)
        d.ways[50]=OsmWay(50,[8,1],{'waterway':'canal','name':'Other Canal','wikidata':'Q3'})
        d.ways[51]=OsmWay(51,[8,3],{'waterway':'canal','name':'Other Canal','wikidata':'Q3'})
        d.relations[300]=OsmRelation(300,{'type':'waterway','waterway':'canal','name':'Other Canal','wikidata':'Q3'},[{'type':'way','ref':50},{'type':'way','ref':51}])
        identity='Q2'
    else:
        d=topology_data('incoming_order');identity='QMAIN'
        if case=='equal_alternatives':
            d.nodes[12].lon=d.nodes[11].lon;d.nodes[12].lat=d.nodes[11].lat
        else:
            for n in d.nodes.values():n.lon=10.;n.lat=51.
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,identity,worker,osmium,monkeypatch)


@pytest.mark.parametrize('seed',range(20))
def test_generated_side_graphs(seed,worker,osmium,tmp_path,monkeypatch):
    import random
    rng=random.Random(seed);d=topology_data('empty')
    nodes=[1,2,3,*range(10,16)]
    for n in nodes:d.nodes[n]=OsmNode(n,10+rng.random()*.01,51+rng.random()*.01)
    edges=[(a,b) for a in nodes for b in nodes if a!=b and rng.random()<.18]
    for wid,(a,b) in zip(rng.sample(range(1000,10000),len(edges)),edges):
        d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side'})
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)
