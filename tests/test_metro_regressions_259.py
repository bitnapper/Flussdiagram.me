import math
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import MouthReceiver, RiverBranch, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, _diagonal_flow_indicator, render_svg


def simple_model():
    return RiverModel("QTEST", "Testgewässer", 1, 2, 1, [1, 2], events=[
        RiverEvent(1, 0, "mouth", None), RiverEvent(2, 1, "source", None),
    ])


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("outgoing", [False, True])
@pytest.mark.parametrize("line_width", [5, 8])
def test_label_baseline_follows_lower_stroke_edge(sign, outgoing, line_width):
    label = metro.MetroLabel(("branch", 1), .5, sign, 0, 42, outgoing,
                             ["Zufluss"], line_width=line_width)
    label.position()
    angle = math.radians(label.angle)
    normal_offset = (-(label.x - label.outer_x) * math.sin(angle)
                     + (label.y - label.outer_y) * math.cos(angle))
    assert normal_offset == pytest.approx(line_width / 2)


def test_multiline_bottom_baseline_stays_at_attachment():
    label = metro.MetroLabel(("branch", 1), .5, 1, 0, 42, False, ["Name", "km"])
    label.position()
    root = ET.fromstring(label.markup("label", "branch-label"))
    assert [int(span.get("dy")) for span in root] == [-20, 20]
    assert metro.text_box(label.x, label.y, 0, 1, label.lines)[3] == label.y + 6


def test_single_source_waterway_is_short_and_diagonal(tmp_path):
    model = simple_model()
    model.branches = [RiverBranch(10, "transfer", "Beulenbach", 2, 1,
                                 side="right", transfer_role="destination")]
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    path = root.find(".//*[@id='branch-path-way-10']").get("d").split()
    dx = abs(float(path[4]) - float(path[1]))
    dy = abs(float(path[5]) - float(path[2]))
    assert dx <= 28
    assert dy / dx == pytest.approx(metro.SLOPE, abs=.001)
    assert abs(float(root.find(".//*[@id='branch-label-way-10']").get("transform").split()[0][7:])) == 30


def test_diagonal_chevrons_use_contained_polygons_instead_of_sheared_strokes():
    svg = _diagonal_flow_indicator(10, 20, 52, 44, 5, "flow", "flow-indicator-branch")
    root = ET.fromstring(svg)
    assert "skew" not in svg
    assert "flow-chevron-band" not in svg
    clip = root.find(".//clipPath/rect")
    assert clip.get("height") == "5.00"
    assert root.find(".//g[@clip-path='url(#flow-clip)']") is not None
    assert not root.findall(".//polygon")
    assert root.find('.//rect[@class="flow-pattern"]').get('fill') == 'url(#rfp-chevron-5p00)'
    from riverfahrplan.svg_reuse import complete_svg
    complete = ET.fromstring(complete_svg('<svg xmlns="http://www.w3.org/2000/svg">'+svg+'</svg>'))
    polygons = complete.findall('.//{http://www.w3.org/2000/svg}pattern/{http://www.w3.org/2000/svg}polygon')
    assert len(polygons) == 1
    assert all(abs(float(point.split(",")[1])) <= 2.5
               for polygon in polygons for point in polygon.get("points").split())


def test_source_point_label_clears_waterbody_geometry(tmp_path):
    model = simple_model()
    model.source_waterbody = MouthReceiver("way", 34241420, "Aufzuchtteiche II", "water", None)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale="uniform")
    assert plan.event_label_offsets[("node", 2)] > plan.layout.mouth_receiver_half_width
    output = tmp_path / "pond.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='event-label-node-2']")
    assert abs(float(label.get("x")) - plan.x) > plan.layout.mouth_receiver_half_width


def test_receiving_waterway_not_rendered_again_as_a_transfer(tmp_path):
    model = simple_model()
    model.mouth_receiver = MouthReceiver("way", 10, "Bode", "river", "right", "QBODE")
    model.branches = [RiverBranch(10, "transfer", "Bode", 1, 0,
                                 transfer_role="source", path_node_ids=[1, 3])]
    output = tmp_path / "mouth.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='branch-path-way-10']") is None
    assert root.find(".//*[@id='branch-label-way-10']") is None
    assert root.find(".//*[@id='mouth-receiver-line']") is not None
    label = root.find(".//*[@id='mouth-receiver-label']")
    assert label.get("text-anchor") == "end"
    assert label.get("transform").startswith("rotate(-30.00")
