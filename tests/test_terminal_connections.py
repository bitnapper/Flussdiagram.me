from pathlib import Path
import pytest
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from native_test_api import build_graph
from native_test_api import build_river_model
from native_test_api import collect_osm_qa_findings

def dataset(reverse=False):
    x=OsmDataset()
    for n,(lon,lat) in {1:(10,51),2:(10.01,51.01),3:(10.02,51),4:(9.99,51),5:(10.03,51),6:(10.01,51),7:(10.005,51.02)}.items():
        x.nodes[n]=OsmNode(n,lon,lat)
    x.ways[10]=OsmWay(10,[2,1] if reverse else [1,2],{'waterway':'canal','name':'Canal','wikidata':'Q1'})
    x.ways[11]=OsmWay(11,[2,3],{'waterway':'canal','name':'Canal','wikidata':'Q1'})
    x.ways[20]=OsmWay(20,[4,1,6,3,5],{'waterway':'river','name':'Parent','wikidata':'Q2'})
    x.ways[30]=OsmWay(30,[7,2],{'waterway':'stream','name':'Tributary'})
    x.relations[100]=OsmRelation(100,{'type':'waterway','waterway':'canal','name':'Canal','wikidata':'Q1'},
                                 [{'type':'way','ref':w,'role':''} for w in [10,11]])
    x.relations[200]=OsmRelation(200,{'type':'waterway','waterway':'river','name':'Parent','wikidata':'Q2'},
                                 [{'type':'way','ref':20,'role':''}])
    return x

def model(x,qid='Q1'):
    g=build_graph(x,qid)
    return g,build_river_model(x,g,qid)

@pytest.mark.parametrize('reverse',[False,True])
def test_parent_is_source_and_receiver_not_side_stream(reverse):
    x=dataset(reverse);g,m=model(x)
    assert (m.source_node_id,m.mouth_node_id)==(1,3)
    assert m.source_kind=='diversion'
    assert m.source_donor.osm_id==m.mouth_receiver.osm_id==200
    assert not any(b.label=='Parent' for b in m.branches)
    assert any(b.label=='Tributary' for b in m.branches)
    assert m.main_length_km>0
    qa=collect_osm_qa_findings(x,g,m)
    reversed_findings=[q for q in qa if q.code=='reversed_main_way']
    assert bool(reversed_findings)==reverse
    if reverse:
        assert reversed_findings[0].severity=='error'
        assert reversed_findings[0].osm_id==10
        assert reversed_findings[0].details['node_ids']==[2,1]

def test_inverse_view_retains_canal_as_actual_side_stream():
    _,m=model(dataset(),'Q2')
    assert m.source_donor is None
    assert any(b.label=='Canal' and b.kind=='side_stream' for b in m.branches)

@pytest.mark.parametrize('change,reason', [('contact','additional_contacts'),('incomplete','incomplete_parent_continuation'),
                                        ('direction','uncertain_parent_direction'),('multiple','multiple_parent_rivers')])
def test_ambiguous_parent_not_promoted(change,reason):
    x=dataset()
    if change=='contact':x.ways[20].node_ids=[4,1,2,6,3,5]
    elif change=='incomplete':x.ways[20].node_ids=[1,6,3,5]
    elif change=='direction':x.ways[20].node_ids=[4,1,6,3,6,1,5]
    else:
        x.ways[21]=OsmWay(21,[4,1,6,3,5],{'waterway':'river','wikidata':'Q3'})
        x.relations[201]=OsmRelation(201,{'type':'waterway','waterway':'river','wikidata':'Q3'},[{'type':'way','ref':21,'role':''}])
    g,m=model(x)
    assert m.metadata['terminal_parent_connection'] is None
    assert reason in {d['reason'] for d in m.metadata['terminal_connection_diagnostics']}
    assert any(q.code=='uncertain_terminal_parent_connection' and q.severity=='error' for q in collect_osm_qa_findings(x,g,m))

@pytest.mark.parametrize('target_type', ['river', 'stream', 'drain', 'ditch', 'canal'])
def test_parent_connection_depends_on_identity_and_direction_not_type(target_type):
    x=dataset()
    for wid in [10,11]:x.ways[wid].tags['waterway']=target_type
    x.relations[100].tags['waterway']=target_type
    _,m=model(x)
    assert m.source_donor.osm_id == m.mouth_receiver.osm_id == 200
    assert not any(b.label == 'Parent' for b in m.branches)
    _,parent=model(x,'Q2')
    assert any(b.label == 'Canal' and b.kind == 'side_stream' for b in parent.branches)

def test_real_rhumekanal_old_way_identity_and_mapped_direction_conflicts():
    import json
    fixture=Path(__file__).parent/'fixtures/rhumekanal_terminal_connections.json'
    x=OsmDataset();x.merge_json(json.loads(fixture.read_text()))
    # The old published build had no canal relation and four mapped segments
    # directed against the actual source-to-mouth route through the canal.
    del x.relations[21484910]
    for wid in [323027049,323027051,323027052,323027053]:x.ways[wid].node_ids.reverse()
    g,m=model(x,'W202939662')
    assert (m.source_node_id,m.mouth_node_id)==(2128901999,3298248050)
    assert m.source_donor.osm_id==m.mouth_receiver.osm_id==271838
    assert not any(b.label=='Rhume' for b in m.branches)
    assert {q.osm_id for q in collect_osm_qa_findings(x,g,m) if q.code=='reversed_main_way' and q.severity=='error'}=={323027049,323027051,323027052,323027053}
    assert m.main_length_km==pytest.approx(1.242967,abs=1e-6)

def test_real_rhumekanal_both_diagram_directions():
    import json
    x=OsmDataset();x.merge_json(json.loads((Path(__file__).parent/'fixtures/rhumekanal_terminal_connections.json').read_text()))
    _,canal=model(x,'Q141637948')
    assert canal.source_donor.wikidata_id==canal.mouth_receiver.wikidata_id=='Q521276'
    assert not any(b.label=='Rhume' for b in canal.branches)
    _,parent=model(x,'Q521276')
    assert any(b.label=='Rhumekanal' and b.kind=='side_stream' for b in parent.branches)

def test_standing_water_endpoint_is_not_replaced_by_parent_river():
    x=dataset()
    # Reservoir polygon enclosing the canal's source.
    for n,lon,lat in [(101,9.999,50.999),(102,10.001,50.999),(103,10.001,51.001),(104,9.999,51.001)]:
        x.nodes[n]=OsmNode(n,lon,lat)
    x.ways[90]=OsmWay(90,[101,102,103,104,101],{'natural':'water','water':'reservoir','name':'Reservoir'})
    _,m=model(x)
    assert m.metadata['terminal_parent_connection'] is None

@pytest.mark.parametrize('layout', ['compact', 'metro', 'wide'])
def test_parent_endpoint_lines_render_in_both_layouts(tmp_path, layout):
    from xml.etree import ElementTree as ET
    from native_test_api import render_svg
    _, m = model(dataset(reverse=True))
    p = tmp_path / f'{layout}.svg'
    render_svg(m, p, layout_preset=layout, embedded=True)
    root = ET.parse(p).getroot()
    assert root.find(".//*[@id='source-donor-line']") is not None
    assert root.find(".//*[@id='mouth-receiver-line']") is not None
    assert not any((b.label == 'Parent' for b in m.branches))

@pytest.mark.parametrize('endpoint',[1,3])
@pytest.mark.parametrize('multipolygon',[False,True])
def test_canal_water_surface_does_not_block_parent_connection(endpoint,multipolygon):
    x=dataset(reverse=True)
    n=x.nodes[endpoint]
    for nid,dx,dy in [(101,-.001,-.001),(102,.001,-.001),(103,.001,.001),(104,-.001,.001)]:
        x.nodes[nid]=OsmNode(nid,n.lon+dx,n.lat+dy)
    tags={'natural':'water','water':'canal'}
    x.ways[90]=OsmWay(90,[101,102,103,104,101],{} if multipolygon else tags)
    if multipolygon:x.relations[300]=OsmRelation(300,{'type':'multipolygon',**tags},[{'type':'way','ref':90,'role':'outer'}])
    _,m=model(x)
    assert m.source_donor.osm_id==m.mouth_receiver.osm_id==200
    assert m.source_waterbody is None
    assert not any(b.label=='Parent' for b in m.branches)

@pytest.mark.parametrize('way_only',[False,True])
def test_mixed_direction_canal_retains_both_connections_in_parent_view(way_only):
    import copy
    x=dataset(reverse=True)
    if way_only:
        del x.relations[100]
        for wid in [10,11]:x.ways[wid].tags.pop('wikidata')
    before=copy.deepcopy(x.to_overpass_json())
    g,m=model(x,'Q2')
    canal=[b for b in m.branches if b.label=='Canal']
    assert len(canal)==1 and canal[0].kind=='side_stream'
    assert {c['node_id'] for c in canal[0].connections}=={1,3}
    qa=collect_osm_qa_findings(x,g,m)
    assert any(q.code=='side_network_reversed_canal_way' and q.osm_id==10 and q.severity=='error' for q in qa)
    assert x.to_overpass_json()==before

def test_real_old_canal_direction_conflicts_in_rhume_view():
    import json
    x=OsmDataset();x.merge_json(json.loads((Path(__file__).parent/'fixtures/rhumekanal_terminal_connections.json').read_text()))
    del x.relations[21484910]
    for wid in [323027049,323027051,323027052,323027053]:x.ways[wid].node_ids.reverse()
    g,m=model(x,'Q521276')
    canal=[b for b in m.branches if b.label=='Rhumekanal']
    assert len(canal)==1 and canal[0].kind=='side_stream'
    assert {c['node_id'] for c in canal[0].connections}=={2128901999,3298248050}
    assert {q.osm_id for q in collect_osm_qa_findings(x,g,m) if q.code=='side_network_reversed_canal_way'}=={323027049,323027051,323027052,323027053}

@pytest.mark.parametrize('change',['extra_contact','missing_continuation','unnamed','fork','missing_member'])
def test_uncertain_canal_direction_is_not_inferred(change):
    x=dataset(reverse=True)
    if change=='extra_contact':x.ways[20].node_ids=[4,1,2,6,3,5]
    elif change=='missing_continuation':x.ways[20].node_ids=[1,6,3,5]
    elif change=='unnamed':
        del x.relations[100]
        for wid in [10,11]:x.ways[wid].tags={'waterway':'canal'}
    elif change=='missing_member':x.relations[100].members.append({'type':'way','ref':9999,'role':''})
    else:
        x.ways[12]=OsmWay(12,[2,7],{'waterway':'canal','wikidata':'Q1'})
        x.relations[100].members.append({'type':'way','ref':12,'role':''})
    g,m=model(x,'Q2')
    assert not any(q.code=='side_network_reversed_canal_way' for q in collect_osm_qa_findings(x,g,m))


def test_parent_alternate_route_at_terminal_is_not_an_extra_branch():
    x=dataset()
    x.ways[21]=OsmWay(21,[1,7,6],{'waterway':'river','wikidata':'Q2','name':'Parent'})
    x.relations[200].members.append({'type':'way','ref':21,'role':'side_stream'})
    _,m=model(x)
    assert m.source_donor.osm_id == 200
    assert not any(b.wikidata_id == 'Q2' for b in m.branches)
    # A parent's alternate route contacting the target midway is ambiguous.
    x.ways[21].node_ids=[1,2,6]
    _,m=model(x)
    assert m.metadata['terminal_parent_connection'] is None
    assert 'additional_contacts' in {d['reason'] for d in m.metadata['terminal_connection_diagnostics']}

def muehlengraben_dataset():
    import json
    x=OsmDataset()
    x.merge_json(json.loads((Path(__file__).parent/'fixtures/muehlengraben_terminal_and_lake.json').read_text()))
    return x


@pytest.mark.parametrize('layout', ['compact', 'metro', 'wide'])
def test_real_muehlengraben_terminal_and_lake_svg(tmp_path, layout):
    from xml.etree import ElementTree as ET
    from native_test_api import render_svg
    x = muehlengraben_dataset()
    _, m = model(x, 'Q89992007')
    out = tmp_path / 'river.svg'
    render_svg(m, out, layout_preset=layout, embedded=True)
    root = ET.parse(out).getroot()
    assert root.find(".//*[@id='source-donor-line']") is not None
    assert root.find(".//*[@id='mouth-receiver-line']") is not None
    lake = root.find(".//*[@id='event-relation-72168']")
    assert lake is not None and 'side-event' in lake.attrib['class']
    assert 'Juessee' in ''.join(lake.itertext())
    transform = lake.find(".//*[@id='event-symbol-relation-72168']").attrib['transform']
    assert transform.startswith('translate(')

def test_nearby_lake_without_route_intersection_is_not_attached():
    x=muehlengraben_dataset()
    translated={}
    for wid in [4815218,30670529]:
        for nid in set(x.ways[wid].node_ids):
            if nid not in translated:
                new_id=nid+100000000000
                node=x.nodes[nid]
                x.nodes[new_id]=OsmNode(new_id,node.lon,node.lat-.1)
                translated[nid]=new_id
        x.ways[wid].node_ids=[translated[n] for n in x.ways[wid].node_ids]
    _,m=model(x,'Q89992007')
    assert not any(e.kind=='waterbody' for b in m.branches for e in b.side_events)



def test_schwarzach_arms_rejoin_at_mouth():
    # Q878303: the longer arm continues the upstream way, while the
    # shorter arm reaches the same receiver node. Only the source is a leaf.
    x = OsmDataset()
    for node, (lon, lat) in enumerate([(10, 51), (10.02, 51), (10.03, 51.01),
                                      (10.04, 51), (10.04, 50.99), (10.04, 51.01)], 1):
        x.nodes[node] = OsmNode(node, lon, lat)
    tags = {'waterway': 'river', 'name': 'Schwarzach', 'wikidata': 'Q878303'}
    x.ways[10] = OsmWay(10, [1, 2, 3, 4], tags)
    x.ways[11] = OsmWay(11, [2, 4], tags)
    x.ways[20] = OsmWay(20, [5, 4, 6], {'waterway': 'river', 'name': 'Altmühl', 'wikidata': 'Q2'})
    x.relations[100] = OsmRelation(100, dict(tags, type='waterway'),
                                   [dict(type='way', ref=i, role='') for i in (10, 11)])
    g, m = model(x, 'Q878303')
    assert m.main_path == [4, 2, 1]
    assert (m.source_node_id, m.mouth_node_id) == (1, 4)
    assert m.mouth_receiver.osm_id == 20
    assert not {'mixed_main_way_direction', 'reversed_main_way'} & {
        f.code for f in collect_osm_qa_findings(x, g, m)}
