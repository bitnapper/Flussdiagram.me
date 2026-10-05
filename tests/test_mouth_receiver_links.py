"""Receiver deduplication must retain navigation to existing OSM-only rivers."""
from copy import deepcopy
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.model import RiverBranch, MouthReceiver, RiverModel
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, render_svg


def receiver_model():
    return RiverModel(wikidata_id='Q2138905', name='Rehberger Graben',
        mouth_node_id=2356937194, source_node_id=1, main_length_km=7.23,
        main_path=[2356937194, 1],
        mouth_receiver=MouthReceiver('way', 127948762, 'Gesehr Wasserlauf', 'drain', 'right'),
        branches=[RiverBranch(way_id=127948762, kind='transfer', label='Gesehr Wasserlauf',
            junction_node_id=2356937194, junction_km=0, side='left', relation_id=3019351,
            river_id='R3019351', path_node_ids=[2356937194, 2], transfer_role='source')])


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
@pytest.mark.parametrize('mode', ['host', 'direct', 'standalone', 'none'])
@pytest.mark.parametrize('river_id', ['R3019351', 'W127948762', 'Q141638649'])
def test_osm_receiver_link_preserved_without_duplicate_arm(tmp_path, preset, mode, river_id):
    model = receiver_model()
    model.branches[0].river_id = river_id
    before = deepcopy(model)
    target = tmp_path / 'river.svg'
    render_svg(model, target, layout_preset=preset, waterway_link_mode=mode)
    svg = target.read_text()
    root = ET.fromstring(svg)
    groups = [element for element in root.iter() if element.get('data-wikidata-id' if river_id.startswith('Q') else 'data-river-id') == river_id
              and 'waterway-link' in element.get('class', '')]
    assert len(groups) == (0 if mode == 'none' else 1)
    if groups:
        assert any(e.get('id') == 'mouth-receiver-line' for e in groups[0].iter())
        if mode in {'direct', 'standalone'}:
            suffix = '-standalone' if mode == 'standalone' else ''
            assert groups[0].get('href') == f'{river_id}{suffix}.svg'
        else:
            assert groups[0].get('role') == 'link' and groups[0].get('tabindex') == '0'
    assert 'id="branch-path-way-127948762"' not in svg
    assert model == before


def test_existing_wikidata_receiver_retains_priority(tmp_path):
    model = receiver_model()
    model.mouth_receiver.wikidata_id = 'Q141638649'
    target = tmp_path / 'river.svg'
    render_svg(model, target, waterway_link_mode='host')
    svg = target.read_text()
    assert 'data-wikidata-id="Q141638649"' in svg
    assert 'data-river-id="R3019351"' not in svg


@pytest.mark.parametrize('mismatch', ['junction', 'way', 'ambiguous', 'unknown'])
def test_do_not_guess_receiver_links(tmp_path, mismatch):
    model = receiver_model()
    branch = model.branches[0]
    if mismatch == 'junction':
        branch.junction_node_id = 123
    elif mismatch == 'way':
        branch.way_id = 123
    elif mismatch == 'ambiguous':
        other = deepcopy(branch)
        other.river_id = 'R999'
        model.branches.append(other)
    else:
        branch.river_id = None
    target = tmp_path / 'river.svg'
    render_svg(model, target, waterway_link_mode='host')
    root = ET.fromstring(target.read_text())
    receiver = next(e for e in root.iter() if e.get('id') == 'mouth-receiver-way-127948762')
    parents = {child: parent for parent in root.iter() for child in parent}
    assert 'waterway-link' not in parents[receiver].get('class', '')


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_continuation_stays_on_main_axis_with_horizontal_label(tmp_path, preset):
    model = receiver_model()
    model.mouth_receiver.connection_kind = 'continuation'
    model.mouth_receiver.bank = None
    target = tmp_path / 'river.svg'
    render_svg(model, target, layout_preset=preset, waterway_link_mode='host')
    root = ET.fromstring(target.read_text())
    elements = {element.get('id'): element for element in root.iter() if element.get('id')}
    path = elements['mouth-receiver-line'].get('d').split()
    assert path[1] == path[4] and float(path[5]) > float(path[2])
    assert elements['mouth-receiver-label'].get('transform') is None
    assert 'Fortsetzung:' in target.read_text()
    assert 'data-river-id="R3019351"' in target.read_text()
    assert 'id="flow-mouth-receiver"' in target.read_text()


def test_continuation_requires_unambiguous_direct_topology():
    from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
    from riverfahrplan.graph import build_graph
    from riverfahrplan.hydrology import build_river_model
    ds = OsmDataset(
        nodes={1: OsmNode(1, 10, 51), 2: OsmNode(2, 10, 50.999),
               3: OsmNode(3, 10, 50.998), 4: OsmNode(4, 10.001, 50.999)},
        ways={10: OsmWay(10, [1, 2], {'waterway': 'canal', 'name': 'Rehberger Graben', 'wikidata': 'Q2138905'}),
              20: OsmWay(20, [2, 3], {'waterway': 'drain', 'name': 'Gesehr Wasserlauf', 'tunnel': 'yes'})},
        relations={3019351: OsmRelation(3019351, {'type': 'waterway', 'waterway': 'drain', 'name': 'Gesehr Wasserlauf'},
                                        [{'type': 'way', 'ref': 20, 'role': 'main_stream'}])})
    def model():
        return build_river_model(ds, build_graph(ds, 'Q2138905'), 'Q2138905')
    river = model()
    assert river.mouth_receiver.connection_kind == 'continuation'
    assert river.mouth_receiver.bank is None
    assert river.main_path == [2, 1]
    assert river.mouth_receiver.river_id == 'R3019351'
    before = river.main_length_km
    ds.ways[30] = OsmWay(30, [4, 2], {'waterway': 'stream', 'name': 'Zweiter Zufluss'})
    assert model().mouth_receiver.connection_kind is None
    assert model().main_length_km == before
    del ds.ways[30]
    ds.ways[20].node_ids = [4, 2, 3]  # receiving river already exists upstream
    assert model().mouth_receiver.connection_kind is None
    assert model().main_length_km == before


def test_receiver_identity_works_without_retained_branch(tmp_path):
    model = receiver_model()
    model.mouth_receiver.river_id = 'R3019351'
    model.branches.clear()
    # New metadata survives JSON; old JSON without added fields stays readable.
    model = RiverModel.from_dict(model.as_dict())
    target = tmp_path / 'river.svg'
    render_svg(model, target, waterway_link_mode='host')
    assert 'data-river-id="R3019351"' in target.read_text()
