"""Complete native side association, physical metrics, metadata and alias replay."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import pytest
from riverfahrplan import hydrology, side_feature_assembly, passages, crossings
from riverfahrplan.graph import build_graph
from riverfahrplan.model import RiverBranch, RiverEvent
from riverfahrplan.osm import OsmRelation
from riverfahrplan.water_features import waterway_relation_index
from test_side_point_events_rust import side_data
from test_side_point_events_rust import TAGS
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def prepared(fork=True):
    d=side_data(fork);g=build_graph(d,'QTEST');m=hydrology.build_river_model(d,g,'QTEST')
    branches=deepcopy(m.branches)
    for b in branches:b.side_events.clear();b.side_tributaries.clear()
    return d,g,m,branches


def assemble(d,g,m,branches,backend,worker,index=None,all_native=False):
    mode='rust' if all_native else 'python'
    return hydrology.attach_side_features(d,g,branches,set(m.main_path),m.events,
        relation_index=index or waterway_relation_index(d),main_passages=m.passages,
        backend=backend,rust_command=worker,passages_backend=mode,polygons_backend=mode,
        structure_backend=mode,crossings_backend=mode,underground_flags_backend=mode)


@pytest.mark.parametrize('case',['base','float_ports','last_port','missing_port','zero_total','zero_alternate',
    'reverse_child','main_contact','pressure_child','empty_name','empty_tags','parent_relation',
    'qt_match','name_rank','duplicate_index','retained_objects'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_exact_standalone_association(case,backend,worker):
    d,g,m,branches=prepared();parent=next(b for b in branches if b.kind=='side_stream');index=waterway_relation_index(d)
    if case=='float_ports':
        for c in parent.connections:c['node_id']=float(c['node_id'])
    if case=='last_port':parent.connections.append({'node_id':parent.path_node_ids[0],'role':'outlet','km':2.})
    if case=='missing_port':parent.connections=[c for c in parent.connections if c['role']!='inlet']
    if case=='zero_total':
        for a,b in zip(parent.path_node_ids,parent.path_node_ids[1:]):g.graph[a][b]['length_m']=0.
    if case=='zero_alternate':
        for a,b in zip(parent.side_paths[0]['node_ids'],parent.side_paths[0]['node_ids'][1:]):g.graph[a][b]['length_m']=0.
    if case=='reverse_child':d.ways[204].node_ids.reverse()
    if case=='main_contact':d.ways[204].node_ids=[3,10]
    if case=='pressure_child':d.ways[204].tags['waterway']='pressurised'
    if case=='empty_name':d.ways[204].tags['name']=''
    if case=='empty_tags':d.ways[204].tags.update(name='',wikidata='')
    if case=='parent_relation':index[204]=[d.relations[901]]
    if case in {'qt_match','name_rank','duplicate_index'}:
        d.relations[902]=OsmRelation(902,{'type':'waterway','waterway':'stream','name':''},[{'type':'way','ref':204}])
        d.relations[903]=OsmRelation(903,{'type':'waterway','waterway':'stream','name':'Named relation'},[{'type':'way','ref':204}])
        index[204]=[d.relations[902],d.relations[903]]
        if case=='qt_match':d.ways[204].tags['wikidata']='QCHILD';d.relations[902].tags['wikidata']='QCHILD';d.relations[903].tags['wikidata']='QOTHER'
        if case=='duplicate_index':index[204].insert(0,d.relations[902])
    if case=='retained_objects':
        parent.side_events.extend([RiverEvent(None,5.,'opaque','Earlier',object_type='way',osm_id=999),RiverEvent(None,0.,'opaque','Later',object_type='way',osm_id=998)])
        parent.side_tributaries.extend([RiverBranch(999,'opaque','Existing',1,3.),RiverBranch(998,'opaque','Existing 2',1,0.)])
    initial_events=list(parent.side_events);initial_children=list(parent.side_tributaries);event_list=parent.side_events;child_list=parent.side_tributaries
    expected=deepcopy(branches)
    if case=='zero_alternate':
        # An alternate interior with zero graph length never gets a distance
        # in the reference. Native mode reports the same invalid evidence
        # strictly, rather than inventing a physical/layout coordinate.
        with pytest.raises(KeyError):assemble(d,g,m,expected,'python',worker,index)
        with pytest.raises(ValueError):assemble(d,g,m,branches,backend,worker,index)
        return
    assemble(d,g,m,expected,'python',worker,index)
    assemble(d,g,m,branches,backend,worker,index)
    assert [asdict(b) for b in branches]==[asdict(b) for b in expected]
    assert parent.side_events is event_list and parent.side_tributaries is child_list
    assert all(any(e is old for e in parent.side_events) for old in initial_events)
    assert all(any(c is old for c in parent.side_tributaries) for old in initial_children)


@pytest.mark.parametrize('alias',['parent','events','children','both'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_shared_parent_and_independent_list_aliases(alias,backend,worker):
    d,g,m,branches=prepared();first=next(b for b in branches if b.kind=='side_stream')
    second=first if alias=='parent' else deepcopy(first)
    if alias in {'events','both'}:second.side_events=first.side_events
    if alias in {'children','both'}:second.side_tributaries=first.side_tributaries
    branches.append(second);expected=deepcopy(branches)
    assemble(d,g,m,expected,'python',worker)
    assemble(d,g,m,branches,backend,worker)
    assert [asdict(b) for b in branches]==[asdict(b) for b in expected]
    if alias=='parent':assert branches[0] is branches[-1]
    if alias in {'events','both','parent'}:assert first.side_events is second.side_events
    if alias in {'children','both','parent'}:assert first.side_tributaries is second.side_tributaries


@pytest.mark.parametrize('fork',[False,True])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_full_model(fork,backend,worker):
    d=side_data(fork);g=build_graph(d,'QTEST');expected=hydrology.build_river_model(d,g,'QTEST').as_dict()
    actual=hydrology.build_river_model(d,g,'QTEST',side_features_backend=backend,passages_backend=backend,
        polygons_backend=backend,structure_backend=backend,crossings_backend=backend,underground_flags_backend=backend,rust_command=worker)
    assert actual.as_dict()==expected


def test_native_without_python_assembly_classification_or_relation_selection(worker,monkeypatch):
    d,g,m,branches=prepared();expected=deepcopy(branches);assemble(d,g,m,expected,'python',worker)
    def forbidden(*a,**kw):raise AssertionError('Python side assembly executed')
    monkeypatch.setattr(hydrology,'_attach_side_features_python',forbidden)
    monkeypatch.setattr(hydrology,'waterway_relation_for_ways',forbidden)
    from riverfahrplan import path_events
    monkeypatch.setattr(path_events,'tagged_event',forbidden)
    monkeypatch.setattr(passages,'project_way_events_python',forbidden)
    monkeypatch.setattr(crossings,'find_crossings_python',forbidden)
    assemble(d,g,m,branches,'rust',worker,all_native=True)
    assert [asdict(b) for b in branches]==[asdict(b) for b in expected]


@pytest.mark.parametrize('tags',TAGS)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_shared_feature_rules_in_complete_assembly(tags,backend,worker):
    d,g,m,branches=prepared();d.nodes[11].tags=tags.copy()
    expected=deepcopy(branches);assemble(d,g,m,expected,'python',worker)
    assemble(d,g,m,branches,backend,worker)
    assert [asdict(b) for b in branches]==[asdict(b) for b in expected]


@pytest.mark.parametrize('name',[None,'','Named Way','Straße 🦦'])
@pytest.mark.parametrize('qt',[None,'','QCHILD'])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_empty_and_named_relation_metadata(name,qt,backend,worker):
    d,g,m,branches=prepared();w=d.ways[204]
    if name is None:w.tags.pop('name',None)
    else:w.tags['name']=name
    if qt is None:w.tags.pop('wikidata',None)
    else:w.tags['wikidata']=qt
    d.relations[902]=OsmRelation(902,{'type':'waterway','waterway':'stream','name':'Named relation','wikidata':''},[{'type':'way','ref':204}])
    expected=deepcopy(branches);assemble(d,g,m,expected,'python',worker)
    assemble(d,g,m,branches,backend,worker)
    assert [asdict(b) for b in branches]==[asdict(b) for b in expected]


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,side_features_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]


@pytest.mark.parametrize('change',['schema','parent','distance','point','point_kind','child','owner','event_order','child_order','event_id','event_km','event_kind','event_label'])
def test_corrupt_responses(change,worker,monkeypatch):
    d,g,m,branches=prepared();real=side_feature_assembly._run
    def corrupt(command,mode,payload,timeout,**kw):
        decoder=kw['decoder']
        def decode(v):
            phase=payload['mode']
            if change=='schema':v['schema_version']=True
            if phase=='prepare':
                f=v['frames'][0]
                if change=='parent':f['parent_index']=999
                if change=='distance':f['distances'][0]['distance_m']=float('nan')
                if change=='point':f['point_events'][0]['node_id']=999
                if change=='point_kind':f['point_events'][0]['kind']='fabricated'
                if change=='child':f['children'][0]['way_id']=999
                if change=='owner':f['event_owner']=999
            if phase=='finish':
                p=v['plans'][0]
                if change=='event_order':p['event_order'].reverse()
                if change=='child_order':p['child_order']=[0]*len(p['child_order'])
                if change=='event_id':p['events'][0]['osm_id']=999
                if change=='event_km':p['events'][0]['km']=float('nan')
                if change=='event_kind':p['events'][0]['kind']='fabricated'
                if change=='event_label':p['events'][0]['label']='fabricated'
            return decoder(v)
        return real(command,mode,payload,timeout,decoder=decode)
    monkeypatch.setattr(side_feature_assembly,'_run',corrupt)
    with pytest.raises(ValueError):assemble(d,g,m,branches,'rust',worker)


@pytest.mark.parametrize('payload',[{}, {'schema_version':41,'mode':'unknown'},
    {'schema_version':40,'mode':'finish','frames':[],'external':[],'assigned_events':[]},
    {'schema_version':41,'mode':'finish','frames':[],'external':[{}],'assigned_events':[]},
    {'schema_version':41,'mode':'finish','frames':[],'external':[],'assigned_events':[],'extra':1}])
def test_invalid_requests(payload,worker):
    out=subprocess.run([str(worker),'--side-feature-assembly'],input=json.dumps(payload),text=True,capture_output=True)
    assert out.returncode!=0 and not out.stdout
