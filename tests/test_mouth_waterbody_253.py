"""Synthetic reservoir topology for #253, not a Varleybach OSM extract."""
from xml.etree import ElementTree as ET

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmRelation, OsmWay
from riverfahrplan.svg_renderer import render_svg


def dataset(mouth=(0, 0), water_tags=None):
    coords = {1: mouth, 2: (0, 2), 3: (-2, 0), 4: (2, 0),
              101: (-1, -1), 102: (1, -1), 103: (1, 1), 104: (-1, 1),
              201: (-.2, -.2), 202: (.2, -.2), 203: (.2, .2), 204: (-.2, .2)}
    data = OsmDataset()
    data.merge_json({'elements': [
        *[{'type': 'node', 'id': n, 'lon': x, 'lat': y,
           'tags': {'waterway': 'weir', 'name': 'Quellwehr'} if n == 2 else {}}
          for n, (x, y) in coords.items()],
        {'type': 'way', 'id': 10, 'nodes': [2, 1],
         'tags': {'waterway': 'stream', 'name': 'Testbach', 'wikidata': 'QTEST'}},
        {'type': 'way', 'id': 20, 'nodes': [3, 1, 4],
         'tags': {'waterway': 'river', 'name': 'Testfluss'}},
        {'type': 'way', 'id': 30, 'nodes': [101, 102, 103, 104, 101],
         'tags': water_tags if water_tags is not None else {
             'natural': 'water', 'water': 'reservoir', 'name': 'Testtalsperre', 'wikidata': 'QLAKE'}},
    ]})
    return data


def model(data):
    return build_river_model(data, build_graph(data, 'QTEST'), 'QTEST')


def as_multipolygon(data, hole=False):
    tags = dict(data.ways[30].tags)
    # Split outer ring, second fragment deliberately reversed.
    data.ways[30].node_ids = [101, 102, 103]
    data.ways[31] = OsmWay(31, [101, 104, 103])
    members = [{'type': 'way', 'ref': 30, 'role': 'outer'},
               {'type': 'way', 'ref': 31, 'role': 'outer'}]
    if hole:
        data.ways[40] = OsmWay(40, [201, 202, 203, 204, 201])
        members.append({'type': 'way', 'ref': 40, 'role': 'inner'})
    data.relations[50] = OsmRelation(50, {'type': 'multipolygon', **tags}, members)


def test_mouth_inside_reservoir_prefers_area_without_shared_boundary_node():
    data = dataset()
    result = model(data)
    receiver = result.mouth_receiver
    assert (receiver.object_type, receiver.osm_id, receiver.kind) == ('way', 30, 'reservoir')
    assert receiver.name == 'Testtalsperre'
    assert receiver.wikidata_id == 'QLAKE'
    assert receiver.bank is None
    del data.ways[30]
    baseline = model(data)
    assert baseline.mouth_receiver.name == 'Testfluss'
    assert result.main_path == baseline.main_path == [1, 2]
    assert result.main_length_km == baseline.main_length_km
    assert [(e.node_id, e.km, e.kind) for e in result.events] == [
        (e.node_id, e.km, e.kind) for e in baseline.events]


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
def test_receiving_reservoir_is_rendered_in_each_layout(layout, tmp_path):
    target = tmp_path / f'{layout}.svg'
    render_svg(model(dataset()), target, layout_preset=layout)
    text = ''.join(ET.parse(target).getroot().itertext())
    assert 'Testtalsperre' in text
    assert 'Testfluss' not in text
    root = ET.parse(target).getroot()
    labels = [n for n in root.iter() if n.tag.endswith('text')
              and ''.join(n.itertext()) == 'Testtalsperre']
    assert len(labels) == 1
    assert not any(n.get('id') == 'mouth-receiver-way-30' for n in root.iter())
    assert any(n.get('id') == 'passage-label-way-30' for n in root.iter())


def test_complete_split_multipolygon_uses_relation_identity():
    data = dataset()
    as_multipolygon(data)
    receiver = model(data).mouth_receiver
    assert (receiver.object_type, receiver.osm_id) == ('relation', 50)
    assert receiver.name == 'Testtalsperre'


@pytest.mark.parametrize('defect', ['hole', 'missing_inner', 'open_inner', 'missing_outer', 'missing_node', 'open_way'])
def test_islands_and_incomplete_geometry_do_not_override_river(defect):
    data = dataset()
    if defect == 'open_way':
        data.ways[30].node_ids.pop()
    else:
        as_multipolygon(data, hole=defect in {'hole', 'missing_inner', 'open_inner'})
        if defect == 'missing_inner':
            del data.ways[40]
        elif defect == 'open_inner':
            data.ways[40].node_ids.pop()
        elif defect == 'missing_outer':
            del data.ways[31]
        elif defect == 'missing_node':
            del data.nodes[104]
    assert model(data).mouth_receiver.name == 'Testfluss'


@pytest.mark.parametrize('tags', [
    {'natural': 'water', 'water': 'river'},
    {'natural': 'water', 'water': 'stream'},
    {'natural': 'water', 'waterway': 'riverbank'},
    {'natural': 'wetland', 'wetland': 'swamp'},
])
def test_river_areas_and_wetlands_do_not_override_receiving_river(tags):
    assert model(dataset(water_tags=tags)).mouth_receiver.name == 'Testfluss'


@pytest.mark.parametrize('mouth', [(1, 0), (1, 1)])
def test_mouth_on_water_boundary_is_included(mouth):
    assert model(dataset(mouth)).mouth_receiver.name == 'Testtalsperre'


def test_upstream_lake_passage_does_not_change_mouth_receiver():
    # Main path crosses the lake, but ends beyond it in the receiving river.
    assert model(dataset((0, -2))).mouth_receiver.name == 'Testfluss'


def test_intermittent_reservoir_uses_mapped_area_without_guessing_water_level():
    assert model(dataset(water_tags={
        'natural': 'water', 'water': 'reservoir', 'intermittent': 'yes', 'name': 'Stausee',
    })).mouth_receiver.name == 'Stausee'


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
def test_distinct_waterbody_with_same_name_is_not_suppressed(layout, tmp_path):
    river = model(dataset())
    # Equal labels are not evidence that these are the same OSM object.
    river.mouth_receiver.osm_id = 99
    target = tmp_path / 'distinct.svg'
    render_svg(river, target, layout_preset=layout)
    root = ET.parse(target).getroot()
    assert any(n.get('id') == 'mouth-receiver-way-99' for n in root.iter())
    assert any(n.get('id') == 'passage-label-way-30' for n in root.iter())


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
@pytest.mark.parametrize('kind', ['lake', 'pond', 'reservoir'])
def test_standing_water_endpoints_share_mirrored_rim(tmp_path, layout, kind):
    from riverfahrplan.model import MouthReceiver
    from riverfahrplan.svg_renderer import _terminal_waterbody_arc
    river = model(dataset())
    river.mouth_receiver = MouthReceiver('way', 300, 'Untersee', kind)
    river.source_waterbody = MouthReceiver('way', 40, 'Obersee', kind)
    output = tmp_path / 'terminal.svg'
    render_svg(river, output, layout_preset=layout)
    root = ET.parse(output).getroot()
    elements = {node.get('id'):node for node in root.iter()}
    source = elements['source-waterbody-shape']
    mouth = elements['mouth-receiver-shape']
    assert source.tag.endswith('path') and mouth.tag.endswith('path')
    assert ' 0 0 0 ' in source.get('d')
    assert ' 0 0 1 ' in mouth.get('d')
    assert _terminal_waterbody_arc(100, 200, 50, source=True) == 'M 50 184.00 A 50 16 0 0 0 150 184.00'
    assert _terminal_waterbody_arc(100, 200, 50, source=False) == 'M 50 216.00 A 50 16 0 0 1 150 216.00'
