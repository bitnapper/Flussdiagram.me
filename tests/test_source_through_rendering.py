"""One annotation for a source waterway with directed incoming/outgoing Ways."""
from copy import deepcopy
import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import MouthReceiver, RiverBranch, RiverEvent, RiverModel
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

def source_through_model():
    # Two outgoing flowlines of the same relation must retain both OSM targets.
    return RiverModel("QTEST", "Ableitung", 1, 2, 2.14, [1, 2], branches=[
        RiverBranch(10, "distributary", "Quellfluss", 2, 2.14, side="left", relation_id=100),
        RiverBranch(11, "tributary", "Quellfluss", 2, 2.14, side="right", relation_id=100),
        RiverBranch(12, "distributary", "Quellfluss", 2, 2.14, side="left", relation_id=100),
    ], events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 2.14, "source", "")],
        source_waterbody=MouthReceiver("way", 200, None, "basin"))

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
    from flussdiagramme.river_render_plan_rust import validate_event_symbols
    model = source_through_model()
    source = {"visible_events": [1], "event_symbols": [[1, ""]]}
    validate_event_symbols(source, model)
    with pytest.raises(ValueError, match="missing native event symbol"):
        validate_event_symbols({"visible_events": [0], "event_symbols": [[0, ""]]}, model)
    model.source_waterbody = None
    with pytest.raises(ValueError, match="missing native event symbol"):
        validate_event_symbols(source, model)
