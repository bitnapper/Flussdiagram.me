"""Continuation topology, endpoint kilometre placement and shared annotations."""
from copy import deepcopy
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.model import RiverModel, RiverBranch, RiverEvent, MouthReceiver
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, render_svg


def dataset():
    return OsmDataset(
        nodes={1: OsmNode(1, 10, 51), 2: OsmNode(2, 10, 50.999),
               3: OsmNode(3, 10, 50.998), 4: OsmNode(4, 10.001, 50.999)},
        ways={10: OsmWay(10, [1, 2], {'waterway': 'canal', 'name': 'Rehberger Graben', 'wikidata': 'Q2138905'}),
              20: OsmWay(20, [2, 3], {'waterway': 'drain', 'name': 'Gesehr Wasserlauf', 'wikidata': 'Q141638649'})},
        relations={534574: OsmRelation(534574, {'type': 'waterway', 'waterway': 'canal', 'wikidata': 'Q2138905'},
                                      [{'type': 'way', 'ref': 10}])})


def test_both_directions_use_the_same_continuation_port_without_changing_mainflow():
    ds = dataset()
    rg = build_river_model(ds, build_graph(ds, 'Q2138905'), 'Q2138905')
    gw = build_river_model(ds, build_graph(ds, 'Q141638649'), 'Q141638649')
    assert rg.mouth_receiver.connection_kind == 'continuation'
    assert gw.source_donor.connection_kind == 'continuation'
    assert gw.source_donor.river_id == 'Q2138905'
    assert gw.source_kind == gw.source.kind == 'continuation'
    assert gw.source.object_type == 'way'
    assert gw.main_path == [3, 2] and rg.main_path == [2, 1]
    assert RiverModel.from_dict(gw.as_dict()).source_donor.connection_kind == 'continuation'


@pytest.mark.parametrize('case', ['extra_inflow', 'through_donor', 'outgoing', 'extra_outflow'])
def test_do_not_confuse_diversion_or_confluence_with_source_continuation(case):
    ds = dataset()
    if case == 'extra_inflow':
        ds.ways[30] = OsmWay(30, [4, 2], {'waterway': 'stream', 'name': 'Zweiter Bach'})
    elif case == 'through_donor':
        ds.ways[10].node_ids = [1, 2, 4]
    elif case == 'outgoing':
        ds.ways[10].node_ids = [2, 1]
    else:
        ds.ways[30] = OsmWay(30, [2, 4], {'waterway': 'drain'})
    gw = build_river_model(ds, build_graph(ds, 'Q141638649'), 'Q141638649')
    assert gw.source_donor is None or gw.source_donor.connection_kind != 'continuation'
    assert gw.main_path == [3, 2]


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_source_continuation_vertical_linked_and_single_km_label(tmp_path, preset):
    ds = dataset()
    river = build_river_model(ds, build_graph(ds, 'Q141638649'), 'Q141638649')
    before = deepcopy(river)
    output = tmp_path / 'river.svg'
    render_svg(river, output, layout_preset=preset, waterway_link_mode='host')
    root = ET.fromstring(output.read_text())
    objects = {e.get('id'): e for e in root.iter() if e.get('id')}
    path = objects['source-donor-line'].get('d').split()
    assert path[1] == path[4] and float(path[5]) > float(path[2])
    label = objects['source-donor-label']
    assert 'Rehberger Graben' in ''.join(label.itertext())
    assert f'{river.main_length_km:.1f} km' in ''.join(label.itertext())
    assert label.get('transform') is None
    assert 'event-label-node-2' not in objects
    assert 'data-wikidata-id="Q2138905"' in output.read_text()
    assert 'id="flow-source-donor"' in output.read_text()
    assert river == before


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_zero_km_is_beside_the_continuation(tmp_path, preset):
    ds = dataset()
    river = build_river_model(ds, build_graph(ds, 'Q2138905'), 'Q2138905')
    output = tmp_path / 'river.svg'
    render_svg(river, output, layout_preset=preset)
    root = ET.fromstring(output.read_text())
    objects = {e.get('id'): e for e in root.iter() if e.get('id')}
    label = objects['event-label-node-2']
    line_x = float(objects['mouth-receiver-line'].get('d').split()[1])
    assert label.get('text-anchor') == 'end'
    assert float(label.get('x')) < line_x - 10
    assert ''.join(label.itertext()) == '0.0 km'


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_source_junction_km_is_shared_only_with_a_visible_named_inflow(tmp_path, preset):
    river = RiverModel('Q1', 'Kanal', 1, 2, 1.2, [1, 2],
        events=[RiverEvent(node_id=2, kind='source', km=1.2, label='')],
        branches=[RiverBranch(way_id=10, kind='tributary', label='Quellbach',
                             junction_node_id=2, junction_km=1.2, side='left')])
    output = tmp_path / 'river.svg'
    render_svg(river, output, layout_preset=preset)
    root = ET.fromstring(output.read_text())
    assert not any(e.get('id') == 'event-label-node-2' for e in root.iter())
    assert any('1.2 km' in ''.join(e.itertext()) for e in root.iter()
               if e.get('id') == 'branch-label-way-10')
    river.branches[0].label = None
    render_svg(river, output, layout_preset=preset)
    assert 'id="event-label-node-2"' in output.read_text()
