"""Source waterways follow the same 30-degree geometry as metro branches."""
from copy import deepcopy
import math
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.model import MouthReceiver, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def donor_model(direction="right", name="Radau"):
    return RiverModel("QTEST", "Hanggraben", 1, 2, 1, [1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 1, "source", "")],
        source_donor=MouthReceiver("relation", 100, name, "river", wikidata_id="Q101",
                                  flow_direction=direction))


@pytest.mark.parametrize("direction", ["left", "right", None])
@pytest.mark.parametrize("name", ["Radau", "Ein sehr langer Quellflussname " * 8])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
@pytest.mark.parametrize("embedded", [False, True])
def test_donor_geometry_label_and_canvas_follow_30_degrees(tmp_path, direction, name, scale, embedded):
    model = donor_model(direction, name)
    before = deepcopy(model.as_dict())
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], debug=False,
        embedded=embedded, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale=scale)
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro", vertical_scale=scale,
               embedded=embedded, waterway_link_mode="host")
    root = ET.parse(output).getroot()
    path = list(map(float, [v for v in root.find(".//*[@id='source-donor-line']").get("d").split() if v not in {"M", "L"}]))
    x1, y1, x2, y2 = path
    assert (x1 + x2) / 2 == pytest.approx(plan.x, abs=.01)
    assert (y1 + y2) / 2 == pytest.approx(plan.y(1), abs=.01)
    assert abs((y2 - y1) / (x2 - x1)) == pytest.approx(math.tan(math.radians(30)), abs=.001)
    assert (x2 < x1) == (direction == "left")
    label = root.find(".//*[@id='source-donor-label']")
    angle = float(label.get("transform").split()[0][7:])
    assert angle == (-30 if direction == "left" else 30)
    from riverfahrplan import metro_layout as metro
    box = metro.text_box(float(label.get("x")), float(label.get("y")), angle,
                         1 if direction == "left" else -1, [name])
    assert box[0] >= 0 and box[1] >= 0
    assert box[2] <= plan.width and box[3] <= plan.height
    assert ('id="flow-source-donor"' in output.read_text()) == bool(direction)
    assert 'data-wikidata-id="Q101"' in output.read_text()
    assert model.as_dict() == before


@pytest.mark.parametrize("preset", ["compact", "wide"])
def test_non_diagonal_layout_keeps_horizontal_donor(tmp_path, preset):
    output = tmp_path / "source.svg"
    render_svg(donor_model(), output, layout_preset=preset)
    line = ET.parse(output).getroot().find(".//*[@id='source-donor-line']")
    assert line.get("y1") == line.get("y2")


def test_direct_source_continuation_stays_on_main_stem(tmp_path):
    model = donor_model()
    model.source_donor.connection_kind = "continuation"
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro")
    line = ET.parse(output).getroot().find(".//*[@id='source-donor-line']").get("d").split()
    assert line[1] == line[4]
