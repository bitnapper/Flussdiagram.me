"""Native point/structure/crossing selectors on primary and alternate side routes."""
import json
import subprocess
import pytest
from riverfahrplan import path_events, passages, crossings
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference

TAGS=[{}, {'name':'Unmapped'}, {'waterway':'weir'}, {'waterway':'dam'}, {'waterway':'waterfall'}, {'waterway':'rapids'},
      {'waterway':'lock_gate'}, {'waterway':'sluice_gate'}, {'waterway':'floodgate'}, {'waterway':'fish_pass'},
      {'barrier':'weir'}, {'barrier':'dam'}, {'natural':'spring'}, {'ford':'no'}, {'ford':''},
      {'man_made':'mineshaft','mineshaft_type':'air','disused':'yes'},
      {'man_made':'mineshaft','mineshaft_type':'access'}, {'man_made':'mineshaft','mineshaft_type':'other'},
      {'waterway':'weir','barrier':'dam','natural':'spring','ford':'yes','name':'Priorität 🦦'}]


@pytest.mark.parametrize('tags',TAGS)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_rules_nonzero_unordered_distances_and_large_ids(tags,backend,worker):
    d=OsmDataset();nodes=[9007199254740993,4,2]
    for i in nodes:d.nodes[i]=OsmNode(i,10.,50.,tags.copy())
    distances={nodes[0]:400.123456789,4:100.,2:100.}
    actual=path_events.side_point_events(d,nodes,distances,backend=backend,rust_command=worker)
    expected=path_events.side_point_events_python(d,nodes,distances)
    assert actual==expected and list(actual)==list(expected)
    assert all(e.kind not in {'mouth','source'} for e in actual.values())


def side_data(fork=False):
    d=reference.load_case('multiway_side_stream.json',False)
    d.merge_json({'elements':[
        {'type':'node','id':11,'lon':9.990,'lat':50.003,'tags':{'waterway':'weir','name':'Seitenwehr'}},
        {'type':'node','id':20,'lon':9.985,'lat':50.001},
        {'type':'node','id':21,'lon':9.980,'lat':50.002},
        {'type':'node','id':22,'lon':9.995,'lat':50.002},
        {'type':'way','id':204,'nodes':[20,10],'tags':{'waterway':'stream','name':'Zulauf'}},
        {'type':'way','id':205,'nodes':[11,10],'tags':{'waterway':'dam','name':'Seitendamm'}},
        {'type':'way','id':206,'nodes':[21,22],'tags':{'highway':'service','bridge':'yes','name':'Seitenbrücke'}},
    ]})
    if fork:
        d.merge_json({'elements':[
            {'type':'node','id':12,'lon':9.985,'lat':50.002,'tags':{'waterway':'weir','name':'Fork weir'}},
            {'type':'node','id':23,'lon':9.980,'lat':50.002},
            {'type':'way','id':210,'nodes':[11,12],'tags':{'waterway':'canal'}},
            {'type':'way','id':211,'nodes':[12,10],'tags':{'waterway':'canal'}},
            {'type':'way','id':212,'nodes':[23,12],'tags':{'waterway':'stream','name':'Fork child'}},
            {'type':'way','id':213,'nodes':[11,12],'tags':{'waterway':'weir','name':'Fork structure'}},
            {'type':'relation','id':901,'tags':{'type':'waterway','waterway':'canal','name':'Mühlkanal'},
             'members':[{'type':'way','ref':w,'role':''} for w in (201,202,203,210,211)]},
        ]})
    return d


@pytest.mark.parametrize('fork',[False,True])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_full_side_models(fork,backend,worker):
    d=side_data(fork);g=build_graph(d,'QTEST');expected=build_river_model(d,g,'QTEST')
    actual=build_river_model(d,g,'QTEST',events_backend=backend,structure_backend=backend,crossings_backend=backend,rust_command=worker)
    assert actual.as_dict()==expected.as_dict()
    side=next(b for b in actual.branches if b.kind=='side_stream')
    assert {'Seitenwehr','Seitendamm','Seitenbrücke'}<={e.label for e in side.side_events}
    if fork:assert any(e.side_route_index==0 for e in side.side_events)


def test_blocked_python_classification_projection_and_crossings(worker,monkeypatch):
    d=side_data(True);g=build_graph(d,'QTEST');expected=build_river_model(d,g,'QTEST').as_dict()
    def forbidden(*a,**kw):raise AssertionError('Python side selector executed')
    monkeypatch.setattr(path_events,'tagged_event',forbidden)
    monkeypatch.setattr(path_events,'side_point_events_python',forbidden)
    monkeypatch.setattr(passages,'project_way_events_python',forbidden)
    monkeypatch.setattr(crossings,'find_crossings_python',forbidden)
    actual=build_river_model(d,g,'QTEST',events_backend='rust',structure_backend='rust',crossings_backend='rust',rust_command=worker)
    assert actual.as_dict()==expected


@pytest.mark.parametrize('backend',['rust','compare'])
def test_empty_selection(worker,backend):
    assert path_events.side_point_events(OsmDataset(),[],{},backend=backend,rust_command=worker)=={}


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,events_backend=backend,structure_backend=backend,crossings_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]


@pytest.mark.parametrize('mutation',['schema','duplicate','negative','extra','spec'])
def test_bad_requests(mutation,worker):
    r={'schema_version':36,'nodes':[{'id':1,'distance_m':100.,'tags':{}}],'feature_specs':path_events.feature_rules()}
    if mutation=='schema':r['schema_version']=999
    if mutation=='duplicate':r['nodes']*=2
    if mutation=='negative':r['nodes'][0]['distance_m']=-1.
    if mutation=='extra':r['extra']=1
    if mutation=='spec':r['feature_specs'][0]['kind']=''
    p=subprocess.run([str(worker),'--path-events'],input=json.dumps(r),text=True,capture_output=True)
    assert p.returncode!=0 and not p.stdout
