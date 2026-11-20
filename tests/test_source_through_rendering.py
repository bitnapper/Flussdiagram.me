"""One annotation for a source waterway with directed incoming/outgoing Ways."""
from copy import deepcopy
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import MouthReceiver, RiverBranch, RiverEvent, RiverModel
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def source_through_model():
    # Two outgoing flowlines of the same relation must retain both OSM targets.
    return RiverModel("QTEST", "Ableitung", 1, 2, 2.14, [1, 2], branches=[
        RiverBranch(10, "distributary", "Quellfluss", 2, 2.14, side="left", relation_id=100),
        RiverBranch(11, "tributary", "Quellfluss", 2, 2.14, side="right", relation_id=100),
        RiverBranch(12, "distributary", "Quellfluss", 2, 2.14, side="left", relation_id=100),
    ], events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 2.14, "source", "")],
        source_waterbody=MouthReceiver("way", 200, None, "basin"))


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
def test_identified_source_keeps_connections_and_one_label(tmp_path, reverse, scale):
    model = source_through_model()
    if reverse:
        model.branches.reverse()
    original = deepcopy(model.as_dict())
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro", vertical_scale=scale)
    root = ET.parse(output).getroot()
    labels = root.findall(".//{*}text[@class='branch-label branch-label-tributary metro-label']")
    assert len(labels) == 1
    assert "".join(labels[0].itertext()) == "2.1 km — Quellfluss"
    assert root.find(".//*[@id='branch-label-way-10']") is None
    assert root.find(".//*[@id='branch-label-way-12']") is None
    assert root.find(".//*[@id='event-label-node-2']") is None
    paths = [root.find(f".//*[@id='branch-path-way-{i}']").get("d").split() for i in (10, 11, 12)]
    for path in paths:
        x1, y1, x2, y2 = map(float, [path[1], path[2], path[4], path[5]])
        assert abs(x2 - x1) == 42
        assert abs(y2 - y1) == pytest.approx(42 * metro.SLOPE, abs=.01)
    assert paths[0] == paths[2]
    assert model.as_dict() == original


@pytest.mark.parametrize("change", ["identity", "node", "name", "side", "missing", "incoming_only"])
def test_name_or_rounded_km_does_not_merge_connections(change):
    model = source_through_model()
    model.branches = model.branches[:2]
    if change == "identity": model.branches[0].relation_id = 101
    if change == "node": model.branches[0].junction_node_id = 3
    if change == "name": model.branches[0].label = "Anderer Name"
    if change == "side": model.branches[0].side = "right"
    if change == "missing":
        for branch in model.branches: branch.relation_id = None
    if change == "incoming_only": model.branches[0].kind = "tributary"
    assert metro.source_through_owners(model.branches, model.source_node_id) == {}


@pytest.mark.parametrize("field", ["wikidata_id", "river_id"])
def test_stable_river_identity_also_groups_split_ways(field):
    model = source_through_model()
    for branch in model.branches:
        branch.relation_id = None
        setattr(branch, field, "Q123")
    assert metro.source_through_owners(model.branches, 2) == {10: 11, 11: 11, 12: 11}


@pytest.mark.parametrize("preset", ["compact", "metro", "wide"])
def test_unnamed_source_area_replaces_source_marker(tmp_path, preset):
    model = source_through_model()
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset=preset)
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='event-symbol-node-2']") is None
    area = root.find(".//*[@id='source-waterbody-shape']")
    assert area is not None
    assert root.find(".//*[@id='branch-layer']").find(".//*[@id='source-waterbody-shape']") is None
    assert root.find(".//*[@id='event-layer']").find(".//*[@id='source-waterbody-shape']") is area
    paint_order = list(root.iter())
    assert paint_order.index(area) > paint_order.index(root.find(".//*[@id='main-stem']"))
    for branch in model.branches:
        path = root.find(f".//*[@id='branch-path-way-{branch.way_id}']")
        assert paint_order.index(area) > paint_order.index(path)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS[preset], debug=False, embedded=False,
        legend=False, show_unnamed_tributaries=False, show_fish_passes=False, vertical_scale="uniform")
    assert area.get("transform") == f"translate({plan.x:.2f} {plan.y(model.main_length_km):.2f})"


def test_plain_source_retains_its_marker(tmp_path):
    model = source_through_model()
    model.source_waterbody = None
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro")
    assert ET.parse(output).getroot().find(".//*[@id='event-symbol-node-2']") is not None


def test_native_symbol_validation_only_accepts_replaced_source():
    from riverfahrplan.river_render_plan_rust import validate_event_symbols
    model = source_through_model()
    source = {"visible_events": [1], "event_symbols": [[1, ""]]}
    validate_event_symbols(source, model)
    with pytest.raises(ValueError, match="missing native event symbol"):
        validate_event_symbols({"visible_events": [0], "event_symbols": [[0, ""]]}, model)
    model.source_waterbody = None
    with pytest.raises(ValueError, match="missing native event symbol"):
        validate_event_symbols(source, model)
