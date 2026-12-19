"""Keep point labels near their events when the opposite side has room."""
from copy import deepcopy
import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import RiverBranch, RiverEvent, RiverModel
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

def model_with_obstructed_event(side="left", name=""):
    return RiverModel("QTEST", "Test", 1, 2, 2, [1, 2], branches=[
        RiverBranch(10, "side_stream", "Ein sehr langer Zuflussname", 3, 1.5,
                    side=side, rejoin_node_id=4, rejoin_km=.5),
    ], events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(3, 1.5, "weir", name),
               RiverEvent(2, 2, "source", "")])

@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("name", ["", "Testwehr"])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
@pytest.mark.parametrize("embedded", [False, True])
def test_event_uses_free_side_before_moving_away(tmp_path, side, name, scale, embedded):
    model = model_with_obstructed_event(side, name)
    original = deepcopy(model.as_dict())
    options = dict(debug=False, embedded=embedded, legend=False,
                   show_unnamed_tributaries=False, show_fish_passes=False,
                   vertical_scale=scale)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], **options)
    identity = ("node", 3)
    expected_sign = 1 if side == "left" else -1
    assert plan.event_label_sides[identity] == expected_sign
    assert plan.event_label_offsets[identity] == 24
    assert plan.label_positions[("event", identity)] == plan.y(1.5) + 5
    # The mouth keeps its fixed side, independently of movable event labels.
    assert plan.event_label_sides[("node", 1)] == -1
    output = tmp_path / "test.svg"
    render_svg(model, output, layout_preset="metro", **options)
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='event-label-node-3']")
    assert float(label.get("x")) == plan.x + expected_sign * 24
    assert label.get("text-anchor") == ("start" if expected_sign > 0 else "end")
    expected_text = (f"1.5 km — {name}" if expected_sign > 0 else f"{name} — 1.5 km") if name else "1.5 km"
    assert "".join(label.itertext()) == expected_text
    assert model.as_dict() == original


@pytest.mark.parametrize("side,free_sign", [("left", 1), ("right", -1)])
def test_events_stay_on_free_side_along_parallel_route(side, free_sign):
    model = model_with_obstructed_event(side)
    model.events = [RiverEvent(node, km, "bridge", f"Brücke {node}")
                    for node, km in [(11, 1.3), (12, 1.), (13, .7)]]
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"])
    for event in model.events:
        key = ("node", event.node_id)
        assert plan.event_label_sides[key] == free_sign
        assert plan.event_label_offsets[key] == 24


@pytest.mark.parametrize("side,sign", [("left", -1), ("right", 1)])
def test_outlet_at_intermediate_side_stream_port_has_separate_connector(side, sign):
    model = model_with_obstructed_event(side)
    model.branches[0].connections = [
        {"node_id": 3, "km": 1.5, "role": "outlet"},
        {"node_id": 5, "km": 1., "role": "outlet"},
        {"node_id": 4, "km": .5, "role": "inlet"},
    ]
    model.branches.append(RiverBranch(20, "distributary", "Ausleitung", 5, 1., side=side))
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"])
    connector = plan.metro_labels[("branch", 20)]
    assert connector.origin_x * sign > plan.layout.branch_length
    assert connector.outer_y > plan.y(1.)
