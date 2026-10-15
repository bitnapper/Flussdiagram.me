"""Inverse canal proof, graph edit ordering, identities and full model parity."""
from copy import deepcopy
import json
import subprocess
import pytest
from riverfahrplan import terminal_connections, river_identity, graph as graph_module, sources
from riverfahrplan.graph import build_graph, select_main_path
from riverfahrplan.osm import OsmWay, OsmNode, OsmRelation
from riverfahrplan.side_networks import _non_main_waterway_graph
from riverfahrplan.water_features import waterway_relation_index
from test_terminal_connections import dataset
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case):
    d=dataset(reverse=case!='correct')
    if case=='all_reverse':d.ways[11].node_ids.reverse()
    if case=='way_only':del d.relations[100];[d.ways[w].tags.pop('wikidata') for w in (10,11)]
    if case=='relation_only':d.relations[100].tags.pop('wikidata');[d.ways[w].tags.pop('wikidata') for w in (10,11)]
    if case=='colocated':d.ways[40]=OsmWay(40,[2,1],{'waterway':'stream','name':'Other'})
    if case=='ambiguous_contact':d.ways[20].node_ids=[4,1,2,6,3,5]
    if case=='incomplete_parent':d.ways[20].node_ids=[1,6,3,5]
    if case=='uncertain_parent':d.ways[20].node_ids=[4,1,6,3,6,1,5]
    if case=='wrong_way_identity':d.ways[10].tags['wikidata']='Q99'
    if case=='conflicting_relation':d.relations[101]=OsmRelation(101,{'type':'waterway','waterway':'canal','wikidata':'Q99'},[{'type':'way','ref':10}])
    if case=='excluded_member':d.relations[100].members[0]['role']='side_stream'
    if case=='duplicate_member':d.relations[100].members*=2
    if case=='nested_coverage':
        del d.relations[100];[d.ways[w].tags.pop('wikidata') for w in (10,11)]
        d.relations[101]=OsmRelation(101,{'type':'waterway','waterway':'stream'},[{'type':'way','ref':10}])
        d.relations[102]=OsmRelation(102,{'type':'waterway','waterway':'stream'},[{'type':'relation','ref':101}])
    if case=='missing_node':del d.nodes[2]
    if case=='orphan_segment':
        d.nodes[100]=OsmNode(100,10.01,51.03);d.nodes[101]=OsmNode(101,10.010001,51.03)
        d.ways[10].node_ids += [999,100,101]
    if case=='mixed_way_only_minimum':
        del d.relations[100];[d.ways[w].tags.pop('wikidata') for w in (10,11)]
        d.ways[5]=OsmWay(5,[2,1],{'waterway':'stream','name':'Canal'})
    if case=='unicode_way_only':
        del d.relations[100];[d.ways[w].tags.pop('wikidata') for w in (10,11)]
        d.ways[10].tags['name']=' Straße ';d.ways[11].tags['name']='STRASSE'
    return d


def prepared(d,exclude=False):
    r=build_graph(d,'Q2');_,_,path=select_main_path(r)
    side=_non_main_waterway_graph(d,r,{10} if exclude else ())
    return r,path,side,waterway_relation_index(d)


CASES=['correct','reverse','all_reverse','way_only','relation_only','colocated','ambiguous_contact','incomplete_parent',
       'uncertain_parent','wrong_way_identity','conflicting_relation','excluded_member','duplicate_member','nested_coverage',
       'missing_node','orphan_segment','mixed_way_only_minimum','unicode_way_only']


@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_graph_and_diagnostics(case,backend,worker):
    d=data(case);r,path,side,index=prepared(d);expected=side.copy()
    for a,b,e in side.edges(data=True):expected[a][b]['way_ids']=e['way_ids'].copy()
    before=deepcopy(d.to_overpass_json());result_before=list(r.graph.edges(data=True))
    diagnostics=terminal_connections.orient_proven_returning_canals(d,r,path,expected,index)
    actual=terminal_connections.orient_proven_returning_canals(d,r,path,side,index,backend=backend,waterbodies_backend=backend,rust_command=worker)
    assert actual==diagnostics and list(side)==list(expected) and list(side.edges(data=True))==list(expected.edges(data=True))
    for n in side:assert list(side[n])==list(expected[n]) and list(side.predecessors(n))==list(expected.predecessors(n))
    assert d.to_overpass_json()==before and list(r.graph.edges(data=True))==result_before
    if case=='colocated':assert side[1][2]['way_ids']=={10} and side[2][1]['way_ids']=={40}


@pytest.mark.parametrize('backend',['rust','compare'])
def test_excluded_transfer_not_reintroduced(backend,worker):
    d=data('reverse');r,path,side,index=prepared(d,True)
    before=list(side.edges(data=True))
    assert terminal_connections.orient_proven_returning_canals(d,r,path,side,index,backend=backend,rust_command=worker)==[]
    assert list(side.edges(data=True))==before


def test_native_without_python_identity_component_path_or_proof(worker,monkeypatch):
    d=data('way_only');r,path,side,index=prepared(d)
    def forbidden(*a,**kw):raise AssertionError('Python inverse canal algorithm executed')
    for module,name in [(terminal_connections,'_orient_proven_returning_canals_python'),
                        (terminal_connections,'_returning_waterway_context_python'),
                        (graph_module,'determine_main_way_ids'),(graph_module,'main_component'),(graph_module,'main_path'),
                        (river_identity,'way_only_components'),(sources,'find_mouth_waterbody_python')]:
        monkeypatch.setattr(module,name,forbidden)
    import networkx as nx
    for name in ('is_tree','shortest_path','connected_components'):monkeypatch.setattr(nx,name,forbidden)
    out=terminal_connections.orient_proven_returning_canals(d,r,path,side,index,backend='rust',waterbodies_backend='rust',rust_command=worker)
    assert any(x['way_id']==10 for x in out)


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,canal_backend=backend,waterbodies_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]


@pytest.mark.parametrize('reverse',[False,True])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_full_inverse_model(reverse,backend,worker):
    d=dataset(reverse);r=build_graph(d,'Q2');expected=fixtures.build_river_model(d,r,'Q2').as_dict()
    actual=fixtures.build_river_model(d,r,'Q2',canal_backend=backend,waterbodies_backend=backend,rust_command=worker)
    assert actual.as_dict()==expected


@pytest.mark.parametrize('start',[1,2,3])
@pytest.mark.parametrize('zero',[False,True])
def test_forced_native_path_retains_dijkstra_ties(start,zero,worker):
    import networkx as nx
    from riverfahrplan.canal_orientation import _forced_path
    g=nx.Graph();g.add_edge(1,2,length_m=0. if zero else 1.);g.add_edge(2,3,length_m=0. if zero else 1.)
    assert _forced_path(g,start,worker)==graph_module.main_path(g,start)


@pytest.mark.parametrize('payload',[
    {}, {'schema_version':40,'mode':'unknown'},
    {'schema_version':39,'mode':'inspect','way_ids':[],'main_nodes':[],'node_order':[],'edges':[]},
    {'schema_version':40,'mode':'inspect','way_ids':[],'main_nodes':[],'node_order':[1,1],'edges':[]},
    {'schema_version':40,'mode':'inspect','way_ids':[],'main_nodes':[],'node_order':[1,2],'edges':[{'a':1,'b':2,'way_ids':[1],'length_m':-1.}]},
])
def test_strict_protocol(payload,worker):
    result=subprocess.run([str(worker),'--canal-orientation'],input=json.dumps(payload),text=True,capture_output=True)
    assert result.returncode!=0 and not result.stdout


@pytest.mark.parametrize('mutation',['prepare_way','prepare_edge','inspect_bool','inspect_endpoint','diagnostic_way','edit_length','edit_membership','edit_missing'])
def test_corrupt_native_responses(mutation,worker,monkeypatch):
    from riverfahrplan import canal_orientation as native
    d=data('reverse');r,path,side,index=prepared(d);real=native._run
    def corrupt(command,mode,payload,timeout,**kw):
        decoder=kw['decoder']
        def decode(v):
            phase=payload.get('mode')
            if mutation=='prepare_way' and phase=='prepare':v['candidates'][0]['way_ids'].append(999)
            if mutation=='prepare_edge' and phase=='prepare':v['candidates'][0]['edge_pairs']=[]
            if mutation=='inspect_bool' and phase=='inspect':v['eligible']=1
            if mutation=='inspect_endpoint' and phase=='inspect':v['endpoints'].reverse()
            if mutation=='diagnostic_way' and phase=='finish':v['diagnostics'][0]['way_id']=999
            if mutation=='edit_length' and phase=='finish':v['edits'][0]['length_m']+=1
            if mutation=='edit_membership' and phase=='finish':v['edits'][0]['way_ids']=[999]
            if mutation=='edit_missing' and phase=='finish':v['edits'].pop()
            return decoder(v)
        return real(command,mode,payload,timeout,decoder=decode)
    monkeypatch.setattr(native,'_run',corrupt)
    with pytest.raises(ValueError):terminal_connections.orient_proven_returning_canals(d,r,path,side,index,backend='rust',rust_command=worker)
