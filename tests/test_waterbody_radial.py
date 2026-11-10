import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from riverfahrplan.waterbody_radial import connection_ports, choose_primary_outflow, render_radial


def inputs(coords, order='source_to_mouth', source=None, mouth=None):
    body = {'river_id':'Q1','name':'See','area_m2':100,
            'metadata':{'osm_objects':[{'object_type':'way','osm_id':10}]}}
    polygon = {'type':'Polygon','coordinates':[[[0,0],[2,0],[2,2],[0,2],[0,0]]]}
    river = ({'river_id':'Q2','name':'Bach'}, {'source_waterbody':source,'mouth_receiver':mouth},
             {'features':[{'properties':{'feature_type':'main_stem','coordinate_order':order},
                           'geometry':{'type':'LineString','coordinates':coords}}]})
    return body, polygon, [river]


def test_through_river_has_separate_inlet_and_outlet():
    data = connection_ports(*inputs([[-1,1],[1,1],[3,1]]))
    assert [p['direction'] for p in data['ports']] == ['inflow','outflow']
    assert [p['lon'] for p in data['ports']] == [0,2]


def test_boundary_source_and_mouth_evidence():
    identity = {'object_type':'way','osm_id':10}
    assert connection_ports(*inputs([[2,1],[3,1]],source=identity))['ports'][0]['direction'] == 'outflow'
    assert connection_ports(*inputs([[3,1],[2,1]],mouth=identity))['ports'][0]['direction'] == 'inflow'


def test_unknown_order_and_unproven_terminal_do_not_invent_direction():
    assert all(p['direction']=='unknown' for p in connection_ports(*inputs([[-1,1],[1,1],[3,1]],order=None))['ports'])
    assert connection_ports(*inputs([[2,1],[1,1]]))['ports'][0]['direction'] == 'unknown'


def test_direction_qa_disables_arrows():
    body, polygon, rivers = inputs([[-1,1],[1,1],[3,1]])
    rivers[0][1]['metadata'] = {'qa_findings':[{'code':'reversed_main_way'}]}
    assert all(p['direction']=='unknown' for p in connection_ports(body,polygon,rivers)['ports'])


def test_oderteich_preview_keeps_seven_ports_and_explicit_primary():
    data = json.loads((Path(__file__).parent/'fixtures/oderteich_radial_connections.json').read_text())
    assert len(data['ports']) == 7
    assert sum(p['direction']=='inflow' for p in data['ports']) == 4
    assert sum(p['direction']=='outflow' for p in data['ports']) == 3
    with pytest.raises(ValueError):
        render_radial(data)
    svg = ElementTree.fromstring(render_radial(data,'Q445057'))
    links = svg.findall('{http://www.w3.org/2000/svg}a')
    assert len(links) == 7
    assert sum('Q445057' in a.attrib['href'] for a in links) == 2
    assert 'pipe inflow' in links[0].find('{http://www.w3.org/2000/svg}path').attrib['class']
    primary = links[0].find('{http://www.w3.org/2000/svg}text')
    assert float(primary.attrib['x']) == float(svg.find('{http://www.w3.org/2000/svg}circle').attrib['cx']) and primary.text == 'Oder'


def test_ports_are_evenly_spaced_radial_and_use_three_flow_roles():
    import math
    import re

    data = json.loads((Path(__file__).parent/'fixtures/oderteich_radial_connections.json').read_text())
    svg = ElementTree.fromstring(render_radial(data,'Q445057'))
    ns = '{http://www.w3.org/2000/svg}'
    circle = svg.find(ns+'circle')
    cx, cy, radius = (float(circle.attrib[k]) for k in ('cx', 'cy', 'r'))
    angles = []
    for link in svg.findall(ns+'a'):
        pipe = link.find(ns+'path')
        x1, y1, x2, y2 = map(float, re.findall(r'-?\d+\.\d+', pipe.attrib['d']))
        start = (x1-cx, y1-cy)
        end = (x2-cx, y2-cy)
        assert math.hypot(*start) == pytest.approx(radius, abs=.01)
        assert math.hypot(*end) == pytest.approx(radius + 72, abs=.01)
        assert abs(start[0]*end[1]-start[1]*end[0]) < 3
        angles.append(math.degrees(math.atan2(end[0], -end[1])) % 360)
        assert ('main-flow' in pipe.attrib['class']) == ('Q445057' in link.attrib['href'])
    angles.sort()
    for index, angle in enumerate(angles):
        gap = (angles[(index+1)%len(angles)]-angle) % 360
        assert gap == pytest.approx(360/7, abs=.01)
    assert angles[0] == 0
    assert not any(text.text == 'N' for text in svg.iter(ns+'text'))


def test_primary_selection_uses_evidence_and_keeps_ambiguous_outlets_unresolved():
    data=json.loads((Path(__file__).parent/'fixtures/oderteich_radial_connections.json').read_text())
    assert choose_primary_outflow(data)==('Q445057','unique_through_watercourse')
    data['ports']=[p for p in data['ports'] if p['direction']=='outflow']
    assert choose_primary_outflow(data)==(None,'ambiguous_outflows')
    svg=render_radial(data,allow_unresolved=True)
    root=ElementTree.fromstring(svg)
    ns='{http://www.w3.org/2000/svg}'
    assert len(root.findall(ns+'a'))==3
    assert not any('main-flow' in p.attrib.get('class','') for p in root.iter(ns+'path'))
    assert 'Primärer Abfluss' not in svg
    assert choose_primary_outflow({'ports':[data['ports'][0]]})[1]=='single_outflow'


def test_unresolved_and_empty_diagrams_have_no_invented_chevrons():
    data={'name':'See','river_id':'W1','area_m2':100,'center':[0,0],
          'ports':[{'name':'Unbekannt','river_id':'R2','direction':'unknown','lon':1,'lat':1}]}
    svg=ElementTree.fromstring(render_radial(data,allow_unresolved=True))
    assert not any(p.attrib.get('class')=='chevron' for p in svg.iter('{http://www.w3.org/2000/svg}path'))
    data['ports']=[]
    ElementTree.fromstring(render_radial(data,allow_unresolved=True))


def test_many_long_labels_stay_separated_on_each_side():
    data={'name':'See','river_id':'W1','area_m2':100,'center':[0,0],
          'ports':[{'name':f'Verbundenes Gewässer mit langem Namen {i}','river_id':f'R{i+1}',
                    'direction':'unknown','lon':i+1,'lat':1} for i in range(24)]}
    svg=ElementTree.fromstring(render_radial(data,allow_unresolved=True))
    ns='{http://www.w3.org/2000/svg}'
    _, top, _, height=map(float, svg.attrib['viewBox'].split())
    for side in ('start','end'):
        labels=[]
        for link in svg.findall(ns+'a'):
            texts=link.findall(ns+'text')
            if texts[0].attrib['text-anchor']==side:
                labels.append((float(texts[0].attrib['y']),float(texts[-1].attrib['y'])))
        labels.sort()
        assert all(b[0]-a[1]>=8 for a,b in zip(labels,labels[1:]))
        assert all(top<a<b<top+height for a,b in labels)


def test_eckertalsperre_published_ports_have_ecker_top_and_three_inlets():
    data=json.loads((Path(__file__).parent/'fixtures/eckertalsperre_radial_connections.json').read_text())
    assert choose_primary_outflow(data)==('Q1281562','single_outflow')
    assert sum(p['direction']=='inflow' for p in data['ports'])==3
    svg=ElementTree.fromstring(render_radial(data,'Q1281562'))
    ns='{http://www.w3.org/2000/svg}'
    links=svg.findall(ns+'a')
    assert len(links)==4 and links[0].attrib['data-river-id']=='Q1281562'
    assert 'pipe inflow' in links[0].find(ns+'path').attrib['class']
    cx = float(svg.find(ns+'circle').attrib['cx'])
    assert links[0].find(ns+'path').attrib['d']==f'M {cx:.2f} 262.00 L {cx:.2f} 190.00'
    assert sum(a.attrib['data-river-id']=='Q1281562' for a in links)==2


def test_embedded_is_compact_and_only_standalone_has_heading():
    data=json.loads((Path(__file__).parent/'fixtures/oderteich_radial_connections.json').read_text())
    ns='{http://www.w3.org/2000/svg}'
    for embedded in (True,False):
        root=ElementTree.fromstring(render_radial(data,'Q445057',embedded=embedded))
        assert root.attrib['data-embedded']==str(embedded).lower()
        headings=[t for t in root.iter(ns+'text') if t.attrib.get('class')=='heading']
        assert bool(headings)==(not embedded)
        text=' '.join(t.text or '' for t in root.iter(ns+'text'))
        assert 'Blau:' not in text and 'Chevrons zeigen' not in text
        assert 'Hauptabfluss:' not in text and 'Gleichmäßige Anschlüsse' not in text
        assert any(t.text=='Oderteich' and t.attrib.get('text-anchor')=='middle' for t in root.iter(ns+'text'))
    small=ElementTree.fromstring(render_radial(data,'Q445057'))
    large=ElementTree.fromstring(render_radial(data,'Q445057',embedded=False))
    assert float(small.attrib['height'])<float(large.attrib['height'])


@pytest.mark.parametrize("area, expected", [(None, None), (0, None), (100, "0,01 km² Wasserfläche"), (1234567, "1,24 km² Wasserfläche"), (1000000, "1 km² Wasserfläche")])
def test_water_area_precision_and_absent_values(area, expected):
    data = connection_ports(*inputs([[-1,1],[1,1],[3,1]]))
    data["area_m2"] = area
    svg = render_radial(data)
    if expected:
        assert expected in svg
    else:
        assert "km² Wasserfläche" not in svg


def concave_shore_inputs():
    body, polygon, _ = inputs([])
    polygon['coordinates'] = [[[0, 0], [6, 0], [6, 6], [4, 6], [4, 2],
                               [2, 2], [2, 6], [0, 6], [0, 0]]]
    identity = {'object_type': 'way', 'osm_id': 10}
    rivers = []
    for qid, coords, terminal in [
        ('Q2', [[3, 5], [2, 5]], 'mouth'),
        ('Q3', [[-1, 4], [0, 4]], 'mouth'),
        ('Q4', [[3, 4], [4, 4]], 'mouth'),
        ('Q5', [[6, 4], [7, 4]], 'source'),
    ]:
        _, _, [river] = inputs(coords, **{terminal: identity})
        river[0].update(river_id=qid, name=qid)
        rivers.append(river)
    return body, polygon, rivers


def test_concave_shore_uses_clockwise_ring_and_stable_inlet_anchor():
    body, polygon, rivers = concave_shore_inputs()
    data = connection_ports(body, polygon, rivers)
    expected_ranks = {'Q3': 0, 'Q2': 1, 'Q4': 2, 'Q5': 3}
    assert {p['river_id']: p['shore_order'] for p in data['ports']} == expected_ranks
    ns = '{http://www.w3.org/2000/svg}'
    svg = render_radial(data)
    links = ElementTree.fromstring(svg).findall(ns + 'a')
    assert [a.attrib['data-river-id'] for a in links] == ['Q2', 'Q4', 'Q5', 'Q3']
    assert 'Uferreihenfolge' not in svg

    polygon['coordinates'][0].reverse()
    assert render_radial(connection_ports(body, polygon, rivers[::-1])) == svg

    from copy import deepcopy
    same_point = deepcopy(rivers[0])
    same_point[0].update(river_id='Q6', name='Q6')
    tied = connection_ports(body, polygon, [same_point, *rivers])
    ranks = {p['river_id']: p['shore_order'] for p in tied['ports']}
    assert ranks['Q2'] == ranks['Q6']
    tied_svg = render_radial(tied)
    tied['ports'].reverse()
    assert render_radial(tied) == tied_svg


def test_separate_shores_and_overlaps_have_no_asserted_order():
    body, polygon, rivers = inputs([[-1, 1], [5, 1]])
    other = [[[3, 0], [4, 0], [4, 2], [3, 2], [3, 0]]]
    multi = {'type': 'MultiPolygon', 'coordinates': [polygon['coordinates'], other]}
    data = connection_ports(body, multi, rivers)
    assert len(data['ports']) == 4
    assert all(p['shore_order'] is None for p in data['ports'])
    assert 'Uferreihenfolge' in render_radial(data, allow_unresolved=True)

    [overlap] = connection_ports(*inputs([[-1, 0], [3, 0]]))['ports']
    assert overlap['evidence'] == 'boundary_overlap'
    assert overlap['shore_order'] is None
