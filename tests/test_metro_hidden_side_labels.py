"""Invisible side-arm labels must not push visible neighbouring connections."""
from copy import deepcopy
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def shared_side_connection(side="right", label=None, reverse=False):
    branches = [
        RiverBranch(10, "side_stream", label, 3, .5, side=side,
                    rejoin_node_id=4, rejoin_km=1.5),
        RiverBranch(11, "distributary", "Abfluss", 4, 1.5, side=side),
    ]
    if reverse:
        branches.reverse()
    return RiverModel("QTEST", "Testfluss", 1, 2, 2, [1, 3, 4, 2], branches=branches,
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 2, "source", "")])


def plan_for(model, scale="uniform", debug=False):
    return _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], debug=debug,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale=scale)


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("label", [None, ""])
def test_hidden_side_label_does_not_extend_visible_outlet(tmp_path, side, scale, reverse, label):
    model = shared_side_connection(side, label, reverse)
    original = deepcopy(model.as_dict())
    plan = plan_for(model, scale)
    assert plan.metro_labels[("branch", 10)].lines == []
    outlet = plan.metro_labels[("branch", 11)]
    assert outlet.length == 42
    assert abs(outlet.outer_x - plan.x) == 42
    output = tmp_path / "river.svg"
    render_svg(model, output, embedded=True, layout_preset="metro", vertical_scale=scale)
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='branch-label-way-10']") is None
    assert "Abfluss" in "".join(root.find(".//*[@id='branch-label-way-11']").itertext())
    # The side arm and its two main-course connections remain visible.
    arm = root.find(".//*[@id='branch-path-way-10']").get("d")
    assert f"{plan.x:.2f} {plan.y(.5):.2f}" in arm
    assert f"{plan.x:.2f} {plan.y(1.5):.2f}" in arm
    path = root.find(".//*[@id='branch-path-way-11']").get("d").split()
    assert abs(float(path[4]) - float(path[1])) == 42
    assert model.as_dict() == original


@pytest.mark.parametrize("label,debug", [(None, True), ("Seitenarm", False), ("Seitenarm", True)])
@pytest.mark.parametrize("side", ["left", "right"])
def test_displayed_side_labels_still_reserve_space(tmp_path, label, debug, side):
    model = shared_side_connection(side, label)
    plan = plan_for(model, debug=debug)
    arm, outlet = (plan.metro_labels[("branch", way)] for way in (10, 11))
    assert arm.lines
    assert outlet.length > 42
    output = tmp_path / "river.svg"
    render_svg(model, output, embedded=True, layout_preset="metro", debug=debug)
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='branch-label-way-10']") is not None


def test_unnamed_outlet_retains_its_kilometre_label():
    model = shared_side_connection()
    model.branches[1].label = None
    assert plan_for(model).metro_labels[("branch", 11)].lines == ["1.5 km"]
