import itertools
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel, SourceBranch
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def model_with(branches):
    return RiverModel(
        wikidata_id="QMETRO", name="Metrotest", mouth_node_id=1, source_node_id=2,
        main_length_km=10, main_path=[1, 2], branches=branches,
        events=[RiverEvent(1, 0, "mouth", None), RiverEvent(2, 10, "source", None)],
    )


def plan_for(model, scale="uniform"):
    return _build_render_plan(
        model, SVG_LAYOUT_PRESETS["metro"], debug=False, embedded=True, legend=False,
        show_unnamed_tributaries=True, show_fish_passes=True, vertical_scale=scale,
    )


@pytest.mark.parametrize("sign,side", [(1, "right"), (-1, "left")])
@pytest.mark.parametrize("kind,role,outgoing", [
    ("tributary", None, False), ("distributary", None, True),
    ("transfer", "destination", False), ("transfer", "source", True),
])
def test_connections_and_labels_follow_direction(sign, side, kind, role, outgoing, tmp_path):
    branch = RiverBranch(101, kind, "Seitengewässer", 3, 5, side=side, transfer_role=role)
    model = model_with([branch])
    plan = plan_for(model)
    spec = plan.metro_labels[("branch", 101)]
    assert (spec.outer_y > plan.y(5)) == outgoing
    assert spec.angle == sign * (30 if outgoing else -30)
    assert abs(spec.outer_x - plan.x) < SVG_LAYOUT_PRESETS["compact"].branch_length
    assert (spec.x > spec.outer_x) == (sign > 0)
    output = tmp_path / "metro.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='branch-label-way-101']")
    assert label.get("text-anchor") == ("start" if sign > 0 else "end")
    assert label.get("transform").startswith(f"rotate({spec.angle:.2f}")


@pytest.mark.parametrize("scale", ["uniform", "proportional"])
def test_dense_long_labels_reserve_rotated_bounds_and_canvas(scale):
    branches = [RiverBranch(
        index + 100, "distributary" if index % 3 == 0 else "tributary",
        "Sehr langer Gewässername mit mehreren Wörtern und Sonderzeichen Äöß" * 2,
        100 + index, 5 + index / 1000, side="right" if index % 2 else "left",
    ) for index in range(8)]
    # Two same-side inlets at precisely the same node also need separate labels.
    branches.append(RiverBranch(300, "tributary", "Zweiter Zufluss", 100, 5, side="left"))
    plan = plan_for(model_with(branches), scale)
    boxes = [spec.box for spec in plan.metro_labels.values()]
    assert all(not metro.overlaps(a, b, gap=1) for a, b in itertools.combinations(boxes, 2))
    assert all(0 <= box[0] < box[2] <= plan.width for box in boxes)
    assert all(0 <= box[1] < box[3] <= plan.height for box in boxes)
    assert all(len(spec.lines) > 1 for key, spec in plan.metro_labels.items() if key[1] != 300)
    assert plan.y(5) > plan.y(5.001)


def test_tiny_side_elbows_never_reverse_or_exceed_their_span():
    path, first_y, last_y = metro.side_port_path(100, 130, 20, 22)
    assert 20 <= first_y <= last_y <= 22
    assert "L 130.00 21.00" in path
    _, first_y, last_y = metro.side_port_path(100, 130, 22, 20)
    assert 22 >= first_y >= last_y >= 20


def test_nested_tributaries_have_shorter_diagonal_connections(tmp_path):
    child = RiverBranch(201, "tributary", "Innerer Zufluss", 3, 5.5,
                        side_distance_km=.1, side_route_index=0)
    side = RiverBranch(101, "side_stream", "Seitenarm", 3, 5,
                       side="right", rejoin_node_id=4, rejoin_km=6,
                       path_node_ids=[4, 3], path_length_km=1,
                       connections=[{"node_id": 4, "km": 6, "role": "outlet"},
                                    {"node_id": 3, "km": 5, "role": "inlet"}],
                       side_tributaries=[child],
                       side_paths=[{"start_distance_km": .2, "end_distance_km": .8,
                                    "way_ids": [202]}])
    model = model_with([side])
    plan = plan_for(model)
    spec = plan.metro_labels[("side_tributary", 101, 201)]
    assert spec.length < plan.layout.branch_length
    output = tmp_path / "side.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='branch-label-way-201']").get("transform")
    assert root.find(".//*[@id='flow-side-route-101-0-outlet']") is not None
    assert root.find(".//*[@id='flow-side-route-101-0-inlet']") is not None


def test_source_waterway_labels_remain_horizontal_and_fit(tmp_path):
    model = model_with([])
    model.source_branches = [
        SourceBranch(name="Großer Quellfluss mit einem langen Namen", way_id=101),
        SourceBranch(name="Kleiner Quellfluss mit einem langen Namen", way_id=102),
    ]
    output = tmp_path / "source.svg"
    render_svg(model, output, layout_preset="metro")
    root = ET.parse(output).getroot()
    labels = [root.find(f".//*[@id='source-branch-label-way-{way_id}']") for way_id in (101, 102)]
    assert all(label.get("transform") is None for label in labels)
    gap = float(labels[1].get("x")) - float(labels[0].get("x"))
    assert gap > max(metro.text_width(branch.name) for branch in model.source_branches)


def test_point_labels_avoid_rotated_labels():
    branch = RiverBranch(101, "tributary", "Langer Zuflussname am Bauwerk", 3, 5, side="left")
    model = model_with([branch])
    model.events.append(RiverEvent(3, 5, "bridge", "Brücke am selben Knoten"))
    plan = plan_for(model)
    event = model.events[-1]
    sign = plan.event_label_sides[("node", 3)]
    box = metro.text_box(plan.x + sign * 24,
                         plan.label_positions[("event", ("node", 3))],
                         0, sign, [f"{event.label} — 5.0 km"])
    assert not metro.overlaps(box, plan.metro_labels[("branch", 101)].box)


def test_single_source_waterway_uses_inflow_angle():
    branch = RiverBranch(101, "transfer", "Quellbach", 2, 10,
                         side="right", transfer_role="destination")
    plan = plan_for(model_with([branch]))
    assert plan.metro_labels[("branch", 101)].angle == -metro.ANGLE


def test_point_labels_move_outside_a_parallel_side_spine():
    side = RiverBranch(101, "side_stream", "Seitenarm", 3, 4,
                       side="left", rejoin_node_id=4, rejoin_km=6)
    model = model_with([side])
    model.events.append(RiverEvent(3, 5, "bridge", "Brücke"))
    plan = plan_for(model)
    key = ("node", 3)
    # If the free-side heuristic chooses the spine's side, never put text on it.
    if plan.event_label_sides[key] == -1:
        assert plan.event_label_offsets[key] > plan.layout.branch_length
