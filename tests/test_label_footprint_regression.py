import xml.etree.ElementTree as ET
import pytest
from riverfahrplan.model import RiverModel, RiverEvent, RiverBranch
from riverfahrplan import metro_layout as metro
from riverfahrplan.svg_renderer import (_build_render_plan, SVG_LAYOUT_PRESETS,
    render_svg, _metro_ports, _metro_underground_path)


def make_model():
    return RiverModel(
        wikidata_id="Q1", name="Labelprüfung", mouth_node_id=1,
        source_node_id=2, main_length_km=32, main_path=[1, 2],
        events=[
            RiverEvent(node_id=1, kind="mouth", km=0, label=None),
            RiverEvent(node_id=2, kind="source", km=32, label=None),
            RiverEvent(node_id=3, kind="bridge", km=31.8,
                       label="Professor-Dr.-Franke-Brücke"),
            RiverEvent(node_id=4, kind="bridge", km=2.2, label=None),
        ],
        branches=[RiverBranch(
            way_id=10, kind="side_stream", label=None,
            junction_node_id=5, junction_km=31.9, side="left",
            rejoin_node_id=6, rejoin_km=.1,
            connections=[{"node_id": 5, "km": 31.9, "role": "outlet"},
                         {"node_id": 6, "km": .1, "role": "inlet"}],
            path_node_ids=[5, 20, 6],
        )],
    )


@pytest.mark.parametrize('side', ['left', 'right'])
def test_long_bridge_label_stays_at_bridge_with_planned_wrapping(tmp_path, side):
    model = make_model()
    model.branches[0].side = side
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], debug=False,
        embedded=False, legend=False, show_unnamed_tributaries=True,
        show_fish_passes=False, vertical_scale='uniform')
    key = ('event', ('node', 3))
    assert abs(plan.label_positions[key] - plan.y(31.8)) <= 23
    lines = plan.event_label_lines[key[1]]
    assert len(lines) > 1
    assert any('31.8 km' in line for line in lines)
    path = tmp_path / 'river.svg'
    render_svg(model, path, layout_preset='metro', show_unnamed_tributaries=True)
    root = ET.parse(path).getroot()
    label = next(e for e in root.iter() if e.get('id') == 'event-label-node-3')
    assert [e.text for e in label] == lines
    # Verify the actual planned footprint stays inside the document.
    sign = plan.event_label_sides[key[1]]
    xx = plan.x + sign * plan.event_label_offsets[key[1]]
    box = metro.text_box(xx, plan.label_positions[key], 0, sign, lines)
    assert box[0] >= 16 and box[2] <= plan.width - 16


@pytest.mark.parametrize('sign', [-1, 1])
def test_partial_underground_outline_has_joined_elbow(sign):
    branch = make_model().branches[0]
    y = lambda km: 1000 - 20 * km
    _, first, last, ports = _metro_ports(branch, 400, 400 + sign * 42, y)
    path = _metro_underground_path(400, 400 + sign * 42, first, last, ports, y(.1), y(2))
    assert path.count('M ') == 1
    assert path.count('L ') == 2
