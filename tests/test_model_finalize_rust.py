"""Native model finalization preserves identity, ties and empty-value semantics."""
from dataclasses import asdict
import itertools
import json
import subprocess
import pytest
from riverfahrplan import model_finalize as f
from riverfahrplan.model import RiverBranch, RiverEvent, MouthReceiver, RiverSource
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def records():
    branches=[RiverBranch(i,'tributary',str(i),i,km) for i,km in enumerate([2.,0.,2.,-0.,1.,2.],1)]
    events=[RiverEvent(i,km,'weir',str(i),object_type=kind,osm_id=oid) for i,(km,kind,oid) in enumerate([(2.,'way',2),(0.,'node',None),(2.,'way',2),(-0.,'node',0),(2.,'ä',1),(2.,'z',1),(2.,'way',-1)])]
    return events,branches


@pytest.mark.parametrize('case',['single','multiple','missing','empty','existing','wikidata','relation_zero','member_set','absent'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_identities_stable_order_and_object_identity(case,backend,worker):
    events,branches=records();mouth=MouthReceiver('way',1,None,'river');source=RiverSource('named_source','node',100,'Name')
    identities={1:'W1',2:'W2',3:'',4:'W4',5:'W5',6:'W6'}
    if case=='multiple':branches[0].way_ids=[1,2]
    if case=='missing':branches[0].way_ids=[1,99];mouth.osm_id=99
    if case=='empty':identities={i:'' for i in range(1,7)};mouth.river_id=''
    if case=='existing':branches[0].river_id='KEEP';mouth.river_id='KEEP'
    if case=='wikidata':branches[0].wikidata_id='Q1';mouth.wikidata_id='Q1'
    if case=='relation_zero':branches[0].relation_id=0
    if case=='member_set':branches[0].way_ids=[2,2];identities[2]='W1'
    if case=='absent':identities={}
    expected=f.plan_python(events,branches,mouth,None,None,[],identities)
    actual_events,actual_branches,actual_source,kind=f.finalize(events,branches,mouth,None,None,[],identities,source,backend=backend,rust_command=worker)
    assert kind=='point' and actual_source is source and source.kind=='named_source'
    assert all(a is events[i] for a,i in zip(actual_events,expected['event_order']))
    assert all(a is branches[i] for a,i in zip(actual_branches,expected['branch_order']))
    for u in expected['branch_updates']:assert branches[u['index']].river_id==u['river_id']
    if expected['mouth_update'] is not None:assert mouth.river_id==expected['mouth_update']['river_id']


@pytest.mark.parametrize('connection,waterbody,formation',list(itertools.product([None,'continuation','other'],[None,object()],[[],[object()]])))
@pytest.mark.parametrize('backend',['rust','compare'])
def test_source_precedence(connection,waterbody,formation,backend,worker):
    donor=None if connection is None else MouthReceiver('relation',200,'Parent','river',wikidata_id='Q2',connection_kind=connection)
    source=RiverSource('spring','node',1,'Spring',subtype='hot_spring')
    expected=f.plan_python([],[],None,donor,waterbody,formation,{})
    _,_,actual,kind=f.finalize([],[],None,donor,waterbody,formation,{},source,backend=backend,rust_command=worker)
    assert kind==expected['source_kind']
    if donor:assert asdict(actual)==expected['source_override'] and actual.subtype is None
    else:assert actual is source and actual.subtype=='hot_spring'


@pytest.mark.parametrize('side',[None,'left','right','both','Left',''])
@pytest.mark.parametrize('waterway',[None,'','canal'])
def test_donor_receiver(side,waterway,worker):
    b=RiverBranch(10,'side_stream','Parent',1,2.,relation_id=200,side=side,waterway_type=waterway,wikidata_id='')
    assert f.donor_receiver(b,backend='compare',rust_command=worker)==f.donor_python(b)


def test_no_python_finalization(worker,monkeypatch):
    events,branches=records();b=branches[0];b.relation_id=200;b.side='left'
    def forbidden(*a,**kw):raise AssertionError('Python finalization executed')
    monkeypatch.setattr(f,'donor_python',forbidden);monkeypatch.setattr(f,'plan_python',forbidden)
    donor=f.donor_receiver(b,backend='rust',rust_command=worker)
    out=f.finalize(events,branches,None,donor,None,[],{2:'W2'},RiverSource('point','node',1),backend='rust',rust_command=worker)
    assert out[3]=='diversion' and donor.flow_direction=='left'


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_full_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,finalize_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]


@pytest.mark.parametrize('mutation',['schema','mode','extra','nan','branch_extra'])
def test_bad_requests(mutation,worker):
    request={'schema_version':35,'mode':'finalize','donor':None,'mouth':None,'has_waterbody':False,'has_formation':False,'events':[],'branches':[],'identities':{}}
    if mutation=='schema':request['schema_version']=34
    if mutation=='mode':request['mode']='other'
    if mutation=='extra':request['extra']=1
    if mutation=='nan':request['events']=[{'km':float('nan'),'object_type':'node','osm_id':1}]
    if mutation=='branch_extra':request['branches']=[{'way_id':1,'way_ids':[],'relation_id':None,'river_id':None,'wikidata_id':None,'junction_km':0.,'extra':1}]
    result=subprocess.run([str(worker),'--model-finalize'],input=json.dumps(request),text=True,capture_output=True)
    assert result.returncode!=0 and not result.stdout


@pytest.mark.parametrize('mutation',['duplicate_order','unstable_order','missing_fields','foreign_update','source_override','schema_bool'])
def test_bad_responses(mutation,monkeypatch):
    events,branches=records();plan=f.plan_python(events,branches,None,None,None,[],{1:'W1'})
    if mutation=='duplicate_order':plan['event_order']=[0]*len(events)
    if mutation=='unstable_order':plan['branch_order'].reverse()
    if mutation=='missing_fields':del plan['mouth_update']
    if mutation=='foreign_update':plan['branch_updates']=[{'index':0,'river_id':'OTHER'}]
    if mutation=='source_override':plan['source_override']={}
    if mutation=='schema_bool':plan['schema_version']=True
    monkeypatch.setattr(f,'_run',lambda *a,**kw:kw['decoder'](plan))
    with pytest.raises(ValueError):f.finalize(events,branches,None,None,None,[],{1:'W1'},RiverSource('point','node',1),backend='rust',rust_command='unused')
