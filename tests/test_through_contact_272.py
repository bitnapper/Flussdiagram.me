"""Through contacts must not depend on arbitrary way subdivision."""
import re
import xml.etree.ElementTree as ET

import pytest

from test_side_identity_272 import dataset, model
from riverfahrplan.hydrology import classify_branch
from riverfahrplan.svg_renderer import render_svg, SVG_LAYOUT_PRESETS


@pytest.mark.parametrize('qid,relation,side', [
    ('Q89827788', 534579, 'right'),
    ('Q89890970', 3814886, 'left'),
])
def test_single_interior_contact_continues_across_main(qid, relation, side, tmp_path):
    river = model(dataset(), qid)
    contact = next(b for b in river.branches if b.relation_id == relation)
    assert contact.kind == 'waterway_contact'
    assert contact.side == side  # side of the mapped incoming segment
    assert contact.rejoin_node_id is None
    assert not contact.connections
    assert [e.km for e in river.events] == sorted(e.km for e in river.events)
    for preset in SVG_LAYOUT_PRESETS:
        target = tmp_path / f'{preset}.svg'
        render_svg(river, target, layout_preset=preset, legend=True)
        root = ET.parse(target).getroot()
        path = next(e for e in root.iter() if e.get('id') == f'branch-path-way-{contact.way_id}')
        coords = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', path.get('d'))))
        assert len(coords) == 4
        # Both endpoints are away from the main stem: twice a normal branch.
        assert abs(coords[2] - coords[0]) > 50
        assert 'Durchlaufendes Gewässer' in target.read_text()


def test_endpoint_contacts_keep_flow_roles():
    assert classify_branch([8, 9, 2], {1, 2, 3}, {1: 0, 2: 1, 3: 2}) == ('tributary', 2, None)
    assert classify_branch([2, 9, 8], {1, 2, 3}, {1: 0, 2: 1, 3: 2}) == ('distributary', 2, None)


def test_same_bank_interior_contact_does_not_claim_crossing():
    data = dataset()
    # Move the canal's outgoing neighbor beside its incoming neighbor.
    incoming = data.nodes[1492731040]
    outgoing = data.nodes[6455080746]
    outgoing.lon = incoming.lon
    outgoing.lat = incoming.lat
    river = model(data)
    contact = next(b for b in river.branches if b.relation_id == 534579)
    assert contact.kind != 'waterway_contact'


def test_way_node_density_does_not_choose_contact_flow_role():
    data = dataset()
    way = data.ways[375671861]
    # Insert a harmless subdivision point on the incoming leg.
    from riverfahrplan.osm import OsmNode
    first, last = data.nodes[1492731040], data.nodes[389688060]
    data.nodes[99999] = OsmNode(99999, (first.lon + last.lon) / 2,
                              (first.lat + last.lat) / 2, {})
    way.node_ids.insert(1, 99999)
    river = model(data)
    contact = next(b for b in river.branches if b.relation_id == 534579)
    assert contact.kind == 'waterway_contact'
    assert contact.side == 'right'
    assert river.main_path == model(dataset()).main_path
    assert river.main_length_km == pytest.approx(model(dataset()).main_length_km)
