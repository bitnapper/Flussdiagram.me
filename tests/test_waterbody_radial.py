import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from riverfahrplan.waterbody_radial import connection_ports, render_radial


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
    primary = links[0].find('{http://www.w3.org/2000/svg}text')
    assert primary.attrib['x'] == '520.00' and primary.text == 'Oder'
