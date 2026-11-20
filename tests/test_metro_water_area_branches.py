"""Visible metro connectors at named water surfaces."""
from copy import deepcopy
from dataclasses import replace
import math
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel, RiverPassage
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def water_area_model(kind="reservoir", name="Testsee", branch_kind="tributary", side="left", km=1):
    return RiverModel("QTEST", "Testfluss", 1, 2, 2, [1, 3, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 2, "source", "")],
        branches=[RiverBranch(10, branch_kind, "Testbach", 3, km, side=side,
                              transfer_role="destination" if branch_kind == "transfer" else None)],
        passages=[RiverPassage("way", 20, kind, name, 4, 5, .5, 1.5)])


def plan_for(model, scale="uniform", layout=None):
    return _build_render_plan(model, layout or SVG_LAYOUT_PRESETS["metro"], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale=scale)


@pytest.mark.parametrize("kind", ["lake", "pond", "reservoir", "basin", "sea", "water"])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("branch_kind", ["tributary", "distributary", "transfer", "waterway_contact"])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
def test_named_surface_extends_connector_and_its_label(tmp_path, kind, side, branch_kind, scale):
    model = water_area_model(kind=kind, branch_kind=branch_kind, side=side)
    original = deepcopy(model.as_dict())
    plan = plan_for(model, scale)
    spec = plan.metro_labels[("branch", 10)]
    assert spec.length == 63
    assert abs(spec.outer_x - plan.x) == 63
    assert abs(spec.outer_y - plan.y(1)) == pytest.approx(63 * math.tan(math.radians(30)))
    assert spec.box[2] < plan.x - 37 if side == "left" else spec.box[0] > plan.x + 37
    assert model.as_dict() == original
    output = tmp_path / "water.svg"
    render_svg(model, output, layout_preset="metro", embedded=True, vertical_scale=scale)
    root = ET.parse(output).getroot()
    path = root.find(".//*[@id='branch-path-way-10']").get("d").split()
    # A contact crosses both ways; other branches run from the main stem outward.
    endpoint = path[1:3] if branch_kind == "waterway_contact" else path[4:6]
    assert float(endpoint[0]) == pytest.approx(spec.outer_x, abs=.01)
    assert float(endpoint[1]) == pytest.approx(spec.outer_y, abs=.01)
    assert "Testbach" in "".join(root.find(".//*[@id='branch-label-way-10']").itertext())


@pytest.mark.parametrize("kind,name,km", [
    ("reservoir", None, 1), ("lake", " ", 1),
    ("river", "Flussbett", 1), ("stream", "Bachbett", 1),
    ("canal", "Kanal", 1), ("reservoir", "See", .49), ("reservoir", "See", 1.51),
])
def test_no_extension_without_visible_water_surface_at_connection(kind, name, km):
    assert plan_for(water_area_model(kind, name, km=km)).metro_labels[("branch", 10)].length == 42


@pytest.mark.parametrize("km", [.5, 1.5])
def test_surface_boundaries_count_as_connections(km):
    assert plan_for(water_area_model(km=km)).metro_labels[("branch", 10)].length == 63


def test_clearance_uses_surface_width_for_short_custom_layout():
    layout = replace(SVG_LAYOUT_PRESETS["metro"], branch_length=20)
    spec = plan_for(water_area_model(), layout=layout).metro_labels[("branch", 10)]
    assert spec.length == 37 + 10


def test_nested_surface_uses_outer_width():
    model = water_area_model()
    model.passages.append(RiverPassage("way", 21, "pond", "Innerer See", 6, 7, .75, 1.25))
    layout = replace(SVG_LAYOUT_PRESETS["metro"], branch_length=20)
    assert plan_for(model, layout=layout).metro_labels[("branch", 10)].length == 47


def test_source_and_side_network_keep_their_geometry():
    source = water_area_model(km=2)
    source.branches[0].junction_node_id = 2
    source.passages[0].upstream_km = 2
    assert plan_for(source).metro_labels[("branch", 10)].length == 28
    network = water_area_model(branch_kind="side_stream")
    network.branches[0].rejoin_node_id = 4
    network.branches[0].rejoin_km = .6
    assert plan_for(network).metro_labels[("branch", 10)].length == 42
