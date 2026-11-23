import xml.etree.ElementTree as ET

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import (
    SVG_LAYOUT_PRESETS, _build_render_plan, _horizontal_flow_indicator,
    _metro_ports, _metro_underground_path, _vertical_flow_indicator, render_svg,
)


def model_with_side_features():
    child = RiverBranch(11, "tributary", "Zufluss", 3, .5, side_distance_km=.2)
    arm = RiverBranch(10, "side_stream", "Seitenarm", 2, .8, side="right",
                      rejoin_node_id=1, rejoin_km=.2,
                      side_tributaries=[child], side_events=[
                          RiverEvent(4, .6, "bridge", "Steg", side_distance_km=.1),
                          RiverEvent(5, .4, "named_point", "Messpunkt", side_distance_km=.3),
                      ], underground_sections=[[.2, .3]])
    return RiverModel("QTEST", "Test", 1, 2, 1, [1, 2], branches=[arm], events=[
        RiverEvent(1, 0, "mouth", None), RiverEvent(2, 1, "source", None),
    ])


@pytest.mark.parametrize("preset", ["compact", "metro"])
def test_side_labels_use_names_and_keep_type_in_infobox(tmp_path, preset):
    output = tmp_path / "river.svg"
    render_svg(model_with_side_features(), output, layout_preset=preset, debug=True)
    root = ET.parse(output).getroot()
    for identifier, name in [("branch-label-way-11", "Zufluss"),
                             ("event-label-node-4", "Steg"),
                             ("event-label-node-5", "Messpunkt")]:
        label = root.find(f".//*[@id='{identifier}']")
        assert label is not None
        text = "".join(label.itertext())
        assert name in text
        assert "am Seitenarm" not in text
        assert "Brücke:" not in text
        assert "Benannter Punkt:" not in text
    card = root.find(".//*[@id='debug-card-event-node-4']")
    assert "Brücke: Steg" in "".join(card.itertext())


@pytest.mark.parametrize("sign", [-1, 1])
def test_tunnel_outline_follows_trimmed_spine_and_return_diagonal(sign):
    branch = model_with_side_features().branches[0]
    y = lambda km: 1000 * (1 - km)
    outer_x = sign * 42
    _, first, last, ports = _metro_ports(branch, 0, outer_x, y)
    path = _metro_underground_path(0, outer_x, first, last, ports, y(.2), y(.3))
    coordinates = path.split()
    segments = []
    previous = None
    for index in range(0, len(coordinates), 3):
        command = coordinates[index]
        point = list(map(float, coordinates[index + 1:index + 3]))
        if command == "L":
            segments.append(previous + point)
        previous = point
    assert len(segments) == 2
    spine, diagonal = segments
    assert spine[0] == spine[2] == outer_x
    assert spine[3] == pytest.approx(last, abs=.01)
    assert diagonal[0] != diagonal[2]
    assert min(diagonal[1], diagonal[3]) == pytest.approx(last, abs=.01)
    assert max(diagonal[1], diagonal[3]) == y(.2)


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
def test_all_chevrons_use_one_contained_polygon_pattern(direction):
    helper = _horizontal_flow_indicator if direction in {"left", "right"} else _vertical_flow_indicator
    svg = helper(0, 100, 50, direction, 5, "flow", "test")
    root = ET.fromstring(svg)
    assert not root.findall(".//polygon")
    assert root.find('.//rect[@class="flow-pattern"]').get('fill') == 'url(#rfp-chevron-5p00)' 
    assert "skew" not in svg
    assert "flow-chevron-band" not in svg
    assert root.find(".//clipPath/rect").get("height") == "5.00"


def test_source_confluence_point_labels_stay_near_their_events():
    model = RiverModel("QTEST", "Bode", 1, 2, 1, [1, 2], events=[
        RiverEvent(1, 0, "mouth", None), RiverEvent(2, 1, "formation", None),
        RiverEvent(3, .99, "bridge", None),
    ], branches=[
        RiverBranch(10, "tributary", "Warme Bode", 2, 1, side="left"),
        RiverBranch(11, "tributary", "Kalte Bode", 2, 1, side="right"),
    ])
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale="uniform")
    boxes = [label.box for label in plan.metro_labels.values()]
    for event in model.events[1:]:
        key = ("event", ("node", event.node_id))
        baseline = plan.label_positions[key]
        assert abs(baseline - (plan.y(event.km) + 5)) <= 18
        sign = plan.event_label_sides[("node", event.node_id)]
        x = plan.x + sign * plan.event_label_offsets[("node", event.node_id)]
        box = metro.text_box(x, baseline, 0, sign, [f"{event.km:.1f} km"])
        assert not any(metro.overlaps(box, other, gap=8) for other in boxes)
        boxes.append(box)
