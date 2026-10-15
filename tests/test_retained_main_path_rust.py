"""Native retained graph composition preserves ID collisions and tie order."""
import json
import random
import subprocess

import pytest

from riverfahrplan.graph import build_graph, select_main_path
from riverfahrplan.graph_rust import _decode
from riverfahrplan.main_path_rust import id_order_contract
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, ROOT


def packet(edges, votes=None):
    if votes is None:votes=[(a,b,1) for a,b,length in edges]
    nodes = dict.fromkeys(n for a,b,length in edges for n in (a,b))
    keys = [tuple(sorted((a,b))) for a,b,length in edges]
    return {'schema_version':1,'node_order':list(nodes),
        'edges':[{'nodes':[a,b],'length_m':length,'way_ids':[1],'is_main':True} for a,b,length in edges],
        'directed_votes':[{'nodes':[a,b],'votes':n} for a,b,n in votes],
        'main_way_ids':[1],'main_edge_keys':[list(k) for k in sorted(set(keys))],
        'main_edge_order':[list(k) for k in dict.fromkeys(keys)],'main_way_parts':None}


def request(graph):
    return {'schema_version':74,'graph':graph,'ordering':id_order_contract(),
        'sum_mode':'compensated' if sum([1e16,1.0,1.0])==1e16+2.0 else 'plain'}


def check(expected, actual):
    main,mouth,path=select_main_path(expected)
    assert set(actual)=={'schema_version','selection','node_order','adjacency','graph_node_count','graph_edge_count'}
    assert actual['schema_version']==1
    assert actual['node_order']==list(main)
    assert actual['adjacency']==[[{'node':v,'length_m':d['length_m']} for v,d in main[u].items()] for u in main]
    assert actual['selection']['mouth_node_id']==mouth
    assert actual['selection']['path_node_ids']==path
    assert actual['selection']['component_weight_m']==main.size(weight='length_m')
    assert actual['graph_node_count']==expected.graph.number_of_nodes()
    assert actual['graph_edge_count']==expected.graph.number_of_edges()


@pytest.mark.parametrize('seed',[1904,32191,81551])
def test_random_colliding_signed_ids_components_and_ties(worker,seed):
    rng=random.Random(seed)
    with RustWorkerSession(worker) as session:
        for index in range(80):
            base=rng.choice([1,9007199254740993,-9007199254740993,(1<<61)-1,-(1<<61)])
            nodes=[base+128*n for n in range(rng.randrange(2,65))]
            edges=[(a,b,float(rng.choice([0,1,2,3,1e16]))) for i,a in enumerate(nodes) for b in nodes[i+1:] if rng.random()<.075]
            if not edges:edges=[(nodes[0],nodes[1],1.)]
            rng.shuffle(edges)
            votes=[(a,b,rng.randrange(1,5)) if rng.random()<.5 else (b,a,rng.randrange(1,5)) for a,b,length in edges]
            graph=packet(edges,votes)
            check(_decode(graph),session.call('--graph-main-path',request(graph))['result'])


@pytest.mark.parametrize('size',[4,5,18,19,76,77,306,307,1200,50005,79000])
def test_resizing_and_integer_hash_boundaries(worker,size):
    # Both ID sets and tuple sets cross growth thresholds, including >50000.
    ids=[n*128-9007199254740993 for n in range(size)]
    edges=[(a,b,1.) for a,b in zip(ids,ids[1:])]
    graph=packet(edges)
    with RustWorkerSession(worker) as session:
        check(_decode(graph),session.call('--graph-main-path',request(graph))['result'])


def test_signed_i64_extremes_and_duplicate_integer_hashes(worker):
    ids=[-(1<<63),-(1<<61),-2,-1,0,1,2,(1<<61)-1,1<<61,(1<<63)-1]
    graph=packet([(a,b,1.) for a,b in zip(ids,ids[1:])])
    with RustWorkerSession(worker) as session:
        check(_decode(graph),session.call('--graph-main-path',request(graph))['result'])


@pytest.mark.parametrize('filename,identity',[
 ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
 ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_pbf_to_retained_graph_to_retained_path_without_graph_export(filename,identity,worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    dataset=load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=build_graph(dataset,identity)
    # Compute the reference before disabling all Python graph-selection code.
    selected=select_main_path(expected)
    def forbidden(*args,**kwargs):raise AssertionError('Python path selection invoked')
    monkeypatch.setattr('riverfahrplan.graph.select_main_path',forbidden)
    monkeypatch.setattr('riverfahrplan.main_path_rust.select_main_path_rust',forbidden)
    import networkx as nx
    monkeypatch.setattr(nx.Graph,'subgraph',forbidden)
    monkeypatch.setattr(nx,'connected_components',forbidden)
    with RustWorkerSession(worker) as session:
        session.import_pbf('region',[path],osmium_command=osmium)
        for _ in range(2):
            assert set(session.dataset_graph('region',identity,save_as='graph',return_result=False))=={'retained'}
            assert set(session.graph_main_path('graph',save_as='main',return_result=False))=={'retained'}
            actual=session.get('main')
            main,mouth,nodes=selected
            assert actual['node_order']==list(main)
            assert actual['adjacency']==[[{'node':v,'length_m':d['length_m']} for v,d in main[u].items()] for u in main]
            assert actual['selection']['mouth_node_id']==mouth
            assert actual['selection']['path_node_ids']==nodes
        assert session.stats()['retained_values']==2
        session.drop('graph')
        assert session.get('main')==actual
        with pytest.raises(ValueError,match='unknown retained'):session.graph_main_path('graph')
        assert session.stats()['retained_datasets']==1


@pytest.mark.parametrize('case',['schema','policy','node_order','main_order','main_keys','flag','self_edge','length','votes','missing_votes','extra','empty'])
def test_invalid_retained_graph_request_recovers(worker,case):
    graph=packet([(1,2,1.),(2,3,1.)]);payload=request(graph)
    if case=='schema':payload['schema_version']=73
    elif case=='policy':payload['ordering']='unspecified'
    elif case=='node_order':graph['node_order'].reverse()
    elif case=='main_order':graph['main_edge_order'].append(graph['main_edge_order'][0])
    elif case=='main_keys':graph['main_edge_keys']=[]
    elif case=='flag':graph['edges'][0]['is_main']=False
    elif case=='self_edge':graph['edges'][0]['nodes']=[1,1]
    elif case=='length':graph['edges'][0]['length_m']=-1
    elif case=='votes':graph['directed_votes'][0]['nodes']=[1,3]
    elif case=='missing_votes':graph['directed_votes']=[]
    elif case=='extra':payload['extra']=True
    elif case=='empty':payload['graph']=packet([])
    with RustWorkerSession(worker) as session:
        with pytest.raises(ValueError):session.call('--graph-main-path',payload)
        check(_decode(packet([(1,2,1.)])),session.call('--graph-main-path',request(packet([(1,2,1.)])))['result'])


def test_standalone_request_has_same_composition(worker):
    graph=packet([(1,129,1.),(129,257,1.),(8,9,.1)])
    result=subprocess.run([worker,'--graph-main-path'],input=json.dumps(request(graph)),capture_output=True,text=True,check=True)
    check(_decode(graph),json.loads(result.stdout))
