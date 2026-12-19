import math
import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import MouthReceiver, RiverBranch, RiverEvent, RiverModel
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

def simple_model():
    return RiverModel("QTEST", "Testgewässer", 1, 2, 1, [1, 2], events=[
        RiverEvent(1, 0, "mouth", None), RiverEvent(2, 1, "source", None),
    ])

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
