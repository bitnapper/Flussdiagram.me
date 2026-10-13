"""Complete direct branch metadata, contact proof, missing evidence and ordering."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import pytest
from riverfahrplan import hydrology,direct_branches
from riverfahrplan.graph import build_graph,select_main_path
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from riverfahrplan.water_features import waterway_relation_index
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def data(case='tributary'):
    d=OsmDataset()
    for i in range(1,6):d.nodes[i]=OsmNode(i,10.,50.+i*.001)
    for i,x,y in [(10,9.99,50.002),(11,10.01,50.002),(12,9.995,50.003),(13,10.005,50.003)]:d.nodes[i]=OsmNode(i,x,y)
    d.ways[100]=OsmWay(100,[5,4,3,2,1],{'waterway':'river','wikidata':'Q1','name':'Main'})
    d.relations[900]=OsmRelation(900,{'type':'waterway','waterway':'river','wikidata':'Q1','name':'Main'},[{'type':'way','ref':100}])
    route={'tributary':[10,2],'distributary':[2,10],'mouth':[10,1],'source':[10,5],
        'interior_cross':[10,2,11],'interior_same':[10,2,12],
        'missing_incoming':[10,2,11],'missing_outgoing':[10,2,11],
        'side_complete':[4,10,11,2],'side_reverse':[2,11,10,4],
        'same_main_name':[4,10,11,2],'lost_segment':[4,10,11,2],
        'foreign_membership':[4,10,11,2],'mouth_incomplete':[3,10,1],
        'repeated_adjacent':[10,10,2,2],'repeated_nonadjacent':[10,2,11,2,12],
        'unknown_nodes':[4,10,999,11,2],'empty':[],'singleton':[2]}.get(case,[10,2])
    d.ways[200]=OsmWay(200,route,{'waterway':'stream','name':'Side','ref':'Ref'})
    if case=='same_main_name':d.ways[200].tags['name']='Main'
    if case=='missing_incoming':del d.nodes[10]
    if case=='missing_outgoing':del d.nodes[11]
    if case=='pressure':d.ways[200].tags['waterway']='pressurised'
    if case=='no_flow':d.ways[200].tags['waterway']='dam'
    if case=='tunnel':d.ways[200].tags['tunnel']='yes'
    if case=='relation_name':
        d.ways[200].tags.pop('name');d.relations[901]=OsmRelation(901,{'type':'waterway','waterway':'stream','name':'Named relation'},[{'type':'way','ref':200}])
    return d


def prepared(case):
    d=data(case);r=build_graph(d,'Q1');_,mouth,path=select_main_path(r);dist={path[0]:0.}
    for a,b in zip(path,path[1:]):dist[b]=dist[a]+r.graph[a][b]['length_m']
    if case=='lost_segment':r.graph.remove_edge(10,11)
    if case=='foreign_membership':r.graph[10][11]['way_ids']={999}
    if case=='mouth_incomplete':r.graph.remove_edge(10,1)
    return d,r,path,dist,mouth


def select(d,r,path,dist,mouth,backend,worker,exclusions=(set(),set(),set()),index=None,under='python'):
    return direct_branches.select_direct_branches(d,r,path,dist,set(path),{n:i for i,n in enumerate(path)},mouth,'Main',
        *exclusions,index or waterway_relation_index(d),backend=backend,underground_flags_backend=under,rust_command=worker)


CASES=['tributary','distributary','mouth','source','interior_cross','interior_same','missing_incoming','missing_outgoing',
    'side_complete','side_reverse','same_main_name','lost_segment','foreign_membership','mouth_incomplete','repeated_adjacent',
    'repeated_nonadjacent','unknown_nodes','empty','singleton','pressure','no_flow','tunnel','relation_name']


@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_complete_selection_and_diagnostics(case,backend,worker):
    d,r,path,dist,mouth=prepared(case);before=deepcopy(d.to_overpass_json())
    expected=select(d,r,path,dist,mouth,'python',worker)
    actual=select(d,r,path,dist,mouth,backend,worker,under=backend)
    assert actual[1:]==expected[1:] and [asdict(b) for b in actual[0]]==[asdict(b) for b in expected[0]]
    assert d.to_overpass_json()==before
    if case=='interior_cross':assert actual[0][0].kind=='waterway_contact' and 'junction_in_way_interior' not in actual[0][0].qa_flags
    if case=='mouth_incomplete':assert actual[1]==[200] and actual[2] and not actual[0]
    if case=='same_main_name':assert actual[0][0].label is None and actual[0][0].name_source=='way'


@pytest.mark.parametrize('name',[None,'','Way name','Straße 🦦'])
@pytest.mark.parametrize('qt',[None,'','QCHILD'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_metadata_empty_fallbacks_and_rank(name,qt,backend,worker):
    d,r,path,dist,mouth=prepared('tributary');w=d.ways[200]
    if name is None:w.tags.pop('name',None)
    else:w.tags['name']=name
    if qt is None:w.tags.pop('wikidata',None)
    else:w.tags['wikidata']=qt
    d.relations[901]=OsmRelation(901,{'type':'waterway','waterway':'stream','name':'Relation name','wikidata':''},[{'type':'way','ref':200}])
    expected=select(d,r,path,dist,mouth,'python',worker);actual=select(d,r,path,dist,mouth,backend,worker)
    assert [asdict(b) for b in actual[0]]==[asdict(b) for b in expected[0]] and actual[1:]==expected[1:]


@pytest.mark.parametrize('which',['main','parent','side','transfer'])
def test_excluded_ways_never_reintroduced(which,worker):
    d,r,path,dist,mouth=prepared('tributary');exclusions=[set(),set(),set()]
    if which=='main':r.main_way_ids.add(200)
    else:exclusions[['parent','side','transfer'].index(which)].add(200)
    assert select(d,r,path,dist,mouth,'compare',worker,exclusions)==([],[],[])


def test_no_python_classifier_geometry_metadata_or_detector(worker,monkeypatch):
    d,r,path,dist,mouth=prepared('interior_cross');expected=select(d,r,path,dist,mouth,'python',worker)
    def forbidden(*a,**kw):raise AssertionError('Python direct branch algorithm executed')
    for name in ('_direct_branches_python','classify_branch','branch_side','directed_side_stream_connections','waterway_relation_for_ways'):
        monkeypatch.setattr(hydrology,name,forbidden)
    actual=select(d,r,path,dist,mouth,'rust',worker,under='rust')
    assert [asdict(b) for b in actual[0]]==[asdict(b) for b in expected[0]]


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,direct_branches_backend=backend,underground_flags_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]


@pytest.mark.parametrize('change',['schema','way','path','kind','km','coordinate','relation','flags','suppression','missing'])
def test_corrupt_responses(change,worker,monkeypatch):
    d,r,path,dist,mouth=prepared('lost_segment' if change=='missing' else 'tributary');real=direct_branches._run
    def corrupt(command,mode,payload,timeout,**kw):
        decoder=kw['decoder']
        def decode(v):
            if change=='schema':v['schema_version']=True
            if change=='way':v['branches'][0]['way_id']=999
            if change=='path':v['branches'][0]['path_node_ids']=[]
            if change=='kind':v['branches'][0]['kind']='fabricated'
            if change=='km':v['branches'][0]['junction_km']+=1
            if change=='coordinate':v['branches'][0]['junction_lon']+=1
            if change=='relation':v['branches'][0]['relation_id']=999
            if change=='flags':v['branches'][0]['qa_flags']=['fabricated']
            if change=='suppression':v['suppressed_mouth_way_ids']=[200]
            if change=='missing':v['incomplete_side_paths'][0]['missing_segments']=[[1,2]]
            return decoder(v)
        return real(command,mode,payload,timeout,decoder=decode)
    monkeypatch.setattr(direct_branches,'_run',corrupt)
    with pytest.raises(ValueError):select(d,r,path,dist,mouth,'rust',worker)


@pytest.mark.parametrize('change',['schema','extra','duplicate_way','duplicate_node','duplicate_relation','foreign_index','station'])
def test_invalid_requests(change,worker,monkeypatch):
    d,r,path,dist,mouth=prepared('tributary');captured=[]
    monkeypatch.setattr(direct_branches,'_run',lambda *a,**kw:captured.append(deepcopy(a[2])) or ([],[],[]))
    select(d,r,path,dist,mouth,'rust',worker);p=captured[0]
    if change=='schema':p['schema_version']=41
    if change=='extra':p['extra']=1
    if change=='duplicate_way':p['ways'].append(p['ways'][0])
    if change=='duplicate_node':p['nodes'].append(p['nodes'][0])
    if change=='duplicate_relation':p['relations'].append(p['relations'][0])
    if change=='foreign_index':p['memberships'][200]=[999]
    if change=='station':p['distances'][0]['distance_m']=float('nan')
    out=subprocess.run([str(worker),'--direct-branches'],input=json.dumps(p),text=True,capture_output=True)
    assert out.returncode!=0 and not out.stdout
