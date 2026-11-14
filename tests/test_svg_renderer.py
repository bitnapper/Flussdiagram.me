import json
import os
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.model import (
    MouthReceiver,
    RiverBranch,
    RiverEvent,
    RiverModel,
    RiverPassage,
)
from riverfahrplan.pipeline import load_dataset_file, process
from riverfahrplan.svg_renderer import (
    DEFAULT_STYLESHEET,
    _branch_is_visible,
    _choose_label_side,
    _horizontal_flow_indicator,
    _side_route_offset,
    _spread_label_positions,
    render_svg,
)

FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"


def test_event_label_side_prefers_less_crowded_area():
    candidates = {
        -1: [("left-a", 100), ("left-b", 125)],
        1: [("right-far-away", 400)],
    }
    assert _choose_label_side(candidates, 112, -1) == 1

    empty = {-1: [], 1: []}
    assert _choose_label_side(empty, 112, -1) == -1
    assert _choose_label_side(empty, 112, 1) == 1


def test_unnamed_tributaries_hidden_by_default():
    unnamed_tributary = SimpleNamespace(
        kind="tributary", label=None, waterway_type="stream"
    )
    named_tributary = SimpleNamespace(
        kind="tributary", label="Testbach", waterway_type="stream"
    )
    unnamed_distributary = SimpleNamespace(
        kind="distributary", label=None, waterway_type="canal"
    )

    assert not _branch_is_visible(unnamed_tributary)
    assert _branch_is_visible(unnamed_tributary, show_unnamed_tributaries=True)
    assert _branch_is_visible(named_tributary)
    assert _branch_is_visible(unnamed_distributary)


def test_fish_passes_hidden_by_default_and_use_vector_symbol_when_enabled(tmp_path):
    fish_pass = RiverBranch(
        way_id=900,
        kind="side_stream",
        label="Fischtreppe",
        junction_node_id=2,
        junction_km=4,
        side="right",
        rejoin_node_id=3,
        rejoin_km=6,
        waterway_type="fish_pass",
        connections=[
            {"node_id": 2, "km": 4, "role": "outlet"},
            {"node_id": 3, "km": 6, "role": "inlet"},
        ],
        path_node_ids=[2, 20, 3],
    )
    model = RiverModel(
        wikidata_id="QFISH",
        name="Fischpasstest",
        mouth_node_id=1,
        source_node_id=4,
        main_length_km=10,
        main_path=[1, 2, 3, 4],
        events=[
            RiverEvent(1, 0, "mouth", "", osm_id=1),
            RiverEvent(5, 5, "fish_pass", "Fischaufstieg", osm_id=5),
            RiverEvent(4, 10, "source", "", osm_id=4),
        ],
        branches=[fish_pass],
    )

    assert not _branch_is_visible(fish_pass)
    assert _branch_is_visible(fish_pass, show_fish_passes=True)

    hidden_output = tmp_path / "fish-pass-hidden.svg"
    render_svg(model, hidden_output)
    hidden = hidden_output.read_text(encoding="utf-8")
    assert 'id="branch-way-900"' not in hidden
    assert 'id="event-node-5"' not in hidden
    assert "Fischtreppe" not in hidden
    assert "Fischaufstieg" not in hidden

    visible_output = tmp_path / "fish-pass-visible.svg"
    render_svg(model, visible_output, show_fish_passes=True, legend=True)
    visible = visible_output.read_text(encoding="utf-8")
    assert 'id="branch-way-900"' in visible
    assert "branch-fish-pass" in visible
    assert 'id="fish-pass-symbol-way-900"' in visible
    assert 'id="event-node-5"' in visible
    assert 'id="event-symbol-node-5"' in visible
    assert 'class="fish-pass-symbol-body"' in visible
    assert ">Fischpass</text>" in visible


def test_horizontal_chevron_geometry_matches_flow_direction():
    right = _horizontal_flow_indicator(0, 100, 50, "right", 5, "right", "test")
    left = _horizontal_flow_indicator(0, 100, 50, "left", 5, "left", "test")

    assert 'flow-right' in right
    assert 'rotate(0.0000)' in right
    assert 'flow-left' in left
    assert 'rotate(180.0000)' in left
    for svg in (right, left):
        assert 'class="flow-chevron"' in svg
        assert 'skew' not in svg
        assert 'stroke-dasharray' not in svg


def test_short_inner_side_routes_use_compact_separate_lanes():
    assert _side_route_offset(0, 100, 110) == 16
    assert _side_route_offset(1, 100, 110) == 28
    assert _side_route_offset(0, 100, 300) == 32


@pytest.mark.parametrize("backend", ["python", "rust"])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
def test_metro_short_nested_routes_attach_to_parent_spine(tmp_path, backend, side, scale):
    worker = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND") if backend == "rust" else None
    if backend == "rust" and not worker:
        pytest.skip("optional Rust worker required")

    parent = RiverBranch(
        761284815, "side_stream", None, 20, 2., side=side,
        rejoin_node_id=10, rejoin_km=8.,
        connections=[{"node_id": 10, "km": 8., "role": "outlet"},
                     {"node_id": 20, "km": 2., "role": "inlet"}],
        path_node_ids=[10, 11, 12, 13, 14, 20], path_length_km=6.,
        side_paths=[
            {"start_distance_km": 0.01, "end_distance_km": 0.02,
             "way_ids": [761284814], "start_node_id": 11, "end_node_id": 12, "node_ids": [11, 21, 12]},
            {"start_distance_km": 5.98, "end_distance_km": 5.99,
             "way_ids": [900], "start_node_id": 13, "end_node_id": 14, "node_ids": [13, 22, 14]},
        ],
    )
    model = RiverModel("Q1", "Testfluss", 1, 2, 10., [1, 20, 10, 2], branches=[parent])
    path = tmp_path / "river.svg"
    render_svg(model, path, layout_preset="metro", vertical_scale=scale,
               backend=backend, rust_command=worker)
    elements = {node.get("id"): node for node in ET.parse(path).iter() if node.get("id")}

    def points(element_id):
        parts = elements[element_id].get("d").split()
        return [(float(x), float(y)) for x, y in zip(parts[1::3], parts[2::3])]

    (spine_x, top), (bottom_x, bottom), *ports = points("branch-path-way-761284815")
    assert spine_x == bottom_x
    assert {ports[1], ports[3]} == {(spine_x, top), (spine_x, bottom)}
    for index in range(2):
        start, outer_start, outer_end, end = points(f"side-route-761284815-{index}")
        assert start[0] == end[0] == spine_x
        assert top <= start[1] < end[1] <= bottom
        assert outer_start[0] == outer_end[0] != spine_x


def test_label_positions_keep_minimum_gap_and_bounds():
    positions = _spread_label_positions(
        [("a", 100), ("b", 102), ("c", 104)],
        minimum_gap=18,
        low=90,
        high=150,
    )
    ordered = [positions[key] for key in ("a", "b", "c")]
    assert ordered[0] >= 90
    assert ordered[-1] <= 150
    assert ordered[1] - ordered[0] >= 18
    assert ordered[2] - ordered[1] >= 18


@pytest.mark.parametrize("backend", ["python", "rust"])
@pytest.mark.parametrize("preset", ["compact", "wide", "metro"])
@pytest.mark.parametrize("lake_name", ["Teststausee", ""])
def test_event_label_clears_rendered_water_area(tmp_path, backend, preset, lake_name):
    worker = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND") if backend == "rust" else None
    if backend == "rust" and not worker:
        pytest.skip("optional Rust worker required")
    model = RiverModel(
        "Q1", "Testfluss", 1, 2, 10., [1, 3, 4, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(3, 5, "weir", "Testwehr"),
            RiverEvent(4, 9, "weir", "Oberes Wehr"),
            RiverEvent(2, 10, "source", ""),
        ],
        passages=[
            RiverPassage(
                object_type="way", osm_id=600, kind="reservoir", label=lake_name,
                downstream_node_id=11, upstream_node_id=12,
                downstream_km=2, upstream_km=8,
            ),
        ],
    )
    output = tmp_path / "water-area-event-label.svg"
    render_svg(model, output, layout_preset=preset, backend=backend, rust_command=worker)
    root = ET.parse(output).getroot()
    hitbox = root.find(".//*[@id='event-hitbox-node-3']")
    stem_x = float(hitbox.attrib["d"].split()[1])

    def offset(node_id):
        label = root.find(f".//*[@id='event-label-node-{node_id}']")
        sign = 1 if label.attrib["text-anchor"] == "start" else -1
        return sign * (float(label.attrib["x"]) - stem_x)

    shape = root.find(".//*[@class='passage-shape passage-shape-reservoir']")
    if lake_name:
        assert shape is not None
        assert offset(3) == float(shape.attrib["width"]) / 2 + 24
    else:
        assert shape is None
        assert offset(3) == 24
    assert offset(4) == 24


@pytest.mark.parametrize("backend", ["python", "compare"])
@pytest.mark.parametrize("river", ["schlungwasser", "oder"])
def test_metro_keeps_labels_at_their_feature(tmp_path, backend, river):
    worker = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND") if backend == "compare" else None
    if backend == "compare" and not worker:
        pytest.skip("optional Rust worker required")
    if river == "schlungwasser":
        model = RiverModel(
            "Q138411722", "Schlungwasser", 1, 2, 5., [1, 3, 2],
            events=[RiverEvent(3, 2.7, "bridge", "Radweg Windhausen-Laubhütte")],
        )
    else:
        model = RiverModel(
            "Q445057", "Oder", 1, 2, 56.82, [1, 3, 4, 5, 2],
            branches=[
                RiverBranch(185251184, "transfer", "Hühnerbrühe-Graben", 3, 53.04,
                            side="left", transfer_role="destination"),
                RiverBranch(1470082795, "transfer", "Königsköpfer Graben", 4, 53.17,
                            side="right", transfer_role="destination"),
                RiverBranch(89101329, "tributary", "Rotenbeek", 5, 54.25, side="left"),
            ],
            passages=[RiverPassage("way", 896062955, "reservoir", "Oderteich",
                                   6, 7, 52.96, 54.31)],
        )
    output = tmp_path / f"{river}.svg"
    render_svg(model, output, layout_preset="metro", embedded=True,
               backend=backend, rust_command=worker)
    root = ET.parse(output).getroot()
    if river == "schlungwasser":
        label = root.find(".//*[@id='event-label-node-3']")
        hitbox = root.find(".//*[@id='event-hitbox-node-3']")
        _, start_x, start_y, _, label_x, label_y = hitbox.attrib["d"].split()
        assert start_y == label_y
        assert abs(float(start_x) - float(label_x)) == 24
        assert [line.text for line in label] == ["Radweg Windhausen-Laubhütte —", "2.7 km"]
    else:
        label = root.find(".//*[@id='passage-label-way-896062955']")
        shape = root.find(".//*[@class='passage-shape passage-shape-reservoir']")
        assert label.attrib["text-anchor"] == "end"
        assert float(label.attrib["x"]) == float(shape.attrib["x"]) - 12
        center = float(shape.attrib["y"]) + float(shape.attrib["height"]) / 2
        assert float(label.attrib["y"]) - 4 == pytest.approx(center, abs=0.02)
        assert root.find(".//*[@id='passage-label-leader-way-896062955']") is None


def test_global_label_layout_separates_branch_passage_and_event(tmp_path):
    model = RiverModel(
        wikidata_id="QLABELS",
        name="Beschriftungstest",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(10, 50, "weir", "Testwehr"),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Testbach",
                junction_node_id=10,
                junction_km=50,
                side="left",
            )
        ],
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=600,
                kind="reservoir",
                label="Teststausee",
                downstream_node_id=11,
                upstream_node_id=12,
                downstream_km=49,
                upstream_km=51,
            )
        ],
    )
    output = tmp_path / "global-label-layout.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()

    branch_label = root.find(".//*[@id='branch-label-way-200']")
    passage_label = root.find(".//*[@id='passage-label-way-600']")
    event_label = root.find(".//*[@id='event-label-node-10']")
    assert branch_label is not None
    assert passage_label is not None
    assert event_label is not None

    # The branch keeps its mapped left side. Passage and event labels may use
    # either side, and every pair assigned to the same side is spread apart.
    assert branch_label.attrib["text-anchor"] == "end"
    assert passage_label.attrib["text-anchor"] == "start"
    labels = [branch_label, passage_label, event_label]
    for anchor in ("start", "end"):
        positions = sorted(
            float(label.attrib["y"])
            for label in labels
            if label.attrib["text-anchor"] == anchor
        )
        assert all(
            following - preceding >= 18
            for preceding, following in zip(positions, positions[1:])
        )

    svg = output.read_text(encoding="utf-8")
    assert 'class="passage passage-reservoir passage-depth-0 render-side-right"' in svg
    assert (
        'id="event-label-leader-node-10"' in svg
        or 'id="branch-label-leader-way-200"' in svg
    )


def test_passage_avoids_branch_geometry_and_covers_branch_lines(tmp_path):
    model = RiverModel(
        wikidata_id="QPASSAGEBRANCH",
        name="Gewässer-und-Seitenarm-Test",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=210,
                kind="side_stream",
                label=None,
                junction_node_id=10,
                junction_km=49,
                side="right",
                rejoin_node_id=11,
                rejoin_km=51,
            )
        ],
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=610,
                kind="pond",
                label="Seitenteich",
                downstream_node_id=12,
                upstream_node_id=13,
                downstream_km=49.5,
                upstream_km=50.5,
            )
        ],
    )
    output = tmp_path / "passage-over-branch.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='passage-label-way-610']")
    assert label is not None
    assert label.attrib["text-anchor"] == "end"

    svg = output.read_text(encoding="utf-8")
    assert svg.index('id="branch-layer"') < svg.index('id="passage-layer"')
    assert svg.index('id="passage-layer"') < svg.index('id="main-stem-layer"')


def test_passage_label_moves_beyond_branches_when_both_sides_are_occupied(tmp_path):
    branches = [
        RiverBranch(
            way_id=way_id,
            kind="side_stream",
            label=None,
            junction_node_id=way_id,
            junction_km=49,
            side=side,
            rejoin_node_id=way_id + 10,
            rejoin_km=51,
        )
        for way_id, side in ((220, "left"), (221, "right"))
    ]
    model = RiverModel(
        wikidata_id="QBLOCKEDPASSAGE",
        name="Beidseitig belegter Gewässer-Test",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=branches,
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=620,
                kind="pond",
                label="Mittelteich",
                downstream_node_id=12,
                upstream_node_id=13,
                downstream_km=49.5,
                upstream_km=50.5,
            )
        ],
    )
    output = tmp_path / "passage-beyond-branches.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='passage-label-way-620']")
    assert label is not None
    assert abs(float(label.attrib["x"]) - 400) == 87


def test_branch_labels_stay_outside_their_arms_and_do_not_overlap(tmp_path):
    model = RiverModel(
        wikidata_id="QRIGHT", name="Beschriftungstest",
        mouth_node_id=1, source_node_id=2, main_length_km=100,
        main_path=[1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 100, "source", "")],
        branches=[
            RiverBranch(way_id=201, kind="tributary", label="Rechter Bach",
                        junction_node_id=10, junction_km=50, side="right"),
            RiverBranch(way_id=202, kind="distributary", label="Rechter Abfluss",
                        junction_node_id=10, junction_km=50, side="right"),
            RiverBranch(way_id=203, kind="tributary", label="Linker Bach",
                        junction_node_id=11, junction_km=60, side="left"),
            RiverBranch(way_id=204, kind="side_stream", label="Seitenarm",
                        junction_node_id=12, junction_km=30,
                        rejoin_node_id=13, rejoin_km=40, side="right"),
        ],
    )
    output = tmp_path / "right-labels.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    labels = [root.find(f".//*[@id='branch-label-way-{way_id}']")
              for way_id in (201, 202)]
    assert all(label is not None for label in labels)
    assert all(label.get("text-anchor") == "start" for label in labels)
    assert all(float(label.get("x")) == 487 for label in labels)
    path = root.find(".//*[@id='branch-path-way-201']")
    branch_y = float(path.get("d").split()[2])
    assert all(float(label.get("y")) >= branch_y + 5 for label in labels)
    assert abs(float(labels[0].get("y")) - float(labels[1].get("y"))) >= 18
    left = root.find(".//*[@id='branch-label-way-203']")
    side_stream = root.find(".//*[@id='branch-label-way-204']")
    assert left.get("text-anchor") == "end" and float(left.get("x")) == 313
    assert side_stream.get("text-anchor") == "start"
    assert float(side_stream.get("x")) > 400
    assert "".join(labels[0].itertext()).startswith("50.0 km — Rechter Bach")
    assert "".join(left.itertext()).endswith("— 60.0 km")
    assert "".join(side_stream.itertext()).startswith("30.0–40.0 km — Seitenarm")
    assert root.find(".//*[@id='branch-way-201']").get("data-osm-way-id") == "201"


def test_long_branch_label_wraps_after_dash_and_keeps_kilometre_inside(tmp_path):
    model = RiverModel(
        wikidata_id="QWRAP", name="Umbruchtest",
        mouth_node_id=1, source_node_id=2, main_length_km=10,
        main_path=[1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 10, "source", "")],
        branches=[RiverBranch(
            way_id=210, kind="tributary",
            label="Sehr langer Name eines schmalen zufließenden Gewässers",
            junction_node_id=10, junction_km=5, side="right",
        )],
    )
    output = tmp_path / "wrapped-label.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    label = root.find(".//*[@id='branch-label-way-210']")
    tspans = list(label)

    assert "label-wrapped" in label.get("class")
    assert label.get("text-anchor") == "start"
    assert tspans[0].text == "5.0 km — "
    assert tspans[1].text == "Sehr langer Name eines schmalen zufließenden Gewässers"


def test_side_arm_events_and_tributaries_are_labeled_outward_with_spacing(tmp_path):
    model = RiverModel(
        wikidata_id="QSIDE", name="Seitenarm-Test",
        mouth_node_id=1, source_node_id=2, main_length_km=10,
        main_path=[1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 10, "source", "")],
        branches=[
            RiverBranch(
                way_id=20, kind="side_stream", label="Rechter Arm",
                junction_node_id=3, junction_km=4, rejoin_node_id=4,
                rejoin_km=6, side="right",
                side_events=[RiverEvent(50, 5, "weir", "Oberes Wehr"),
                             RiverEvent(51, 5, "ford", "Alte Furt")],
                side_tributaries=[RiverBranch(
                    way_id=30, kind="tributary", label="Seitenzufluss",
                    junction_node_id=5, junction_km=5,
                )],
            ),
            RiverBranch(
                way_id=21, kind="side_stream", label="Linker Arm",
                junction_node_id=6, junction_km=7, rejoin_node_id=7,
                rejoin_km=8, side="left",
                side_events=[RiverEvent(52, 7.5, "weir", "Unteres Wehr")],
            ),
        ],
    )
    output = tmp_path / "side-labels.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    right_ids = ["branch-label-way-20", "branch-label-way-30",
                 "event-label-node-50", "event-label-node-51"]
    right = [root.find(f".//*[@id='{label_id}']") for label_id in right_ids]
    assert all(label is not None for label in right)
    assert all(label.get("text-anchor") == "start" for label in right)
    assert all(float(label.get("x")) > 475 for label in right)
    positions = sorted(float(label.get("y")) for label in right)
    assert all(b - a >= 18 for a, b in zip(positions, positions[1:]))
    left = root.find(".//*[@id='event-label-node-52']")
    assert left.get("text-anchor") == "end" and float(left.get("x")) < 325
    assert root.find(".//*[@id='event-label-leader-node-51']") is not None


@pytest.mark.parametrize("backend", ["python", "compare"])
@pytest.mark.parametrize("preset", ["compact", "wide", "metro"])
def test_event_type_is_a_tooltip_on_main_and_side_arms(tmp_path, backend, preset):
    worker = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND") if backend == "compare" else None
    if backend == "compare" and not worker:
        pytest.skip("optional Rust worker required")

    model = RiverModel(
        "Q2125403", "Radau", 1, 2, 10., [1, 3, 2],
        events=[RiverEvent(3, 2., "bridge", "Talbrücke")],
        branches=[RiverBranch(
            20, "side_stream", "Hanggraben", 4, 4., side="right",
            rejoin_node_id=5, rejoin_km=8.,
            side_events=[
                RiverEvent(50, 5., "waterfall", "Radauwasserfall"),
                RiverEvent(51, 6., "dam", " Talsperrenmauer "),
                RiverEvent(52, 7., "sluice_gate", ""),
            ],
        )],
    )
    output = tmp_path / "event-tooltips.svg"
    render_svg(model, output, layout_preset=preset, backend=backend, rust_command=worker)
    root = ET.parse(output).getroot()

    for node, title in [(3, "Brücke"), (50, "Wasserfall"), (51, "Staudamm"), (52, "Schütz")]:
        event = root.find(f".//*[@id='event-node-{node}']")
        assert event[0].tag.endswith("}title")
        assert event[0].text == title
    assert root.find(".//*[@id='event-label-node-50']").text == "Radauwasserfall"
    assert root.find(".//*[@id='event-label-node-51']").text == "Talsperrenmauer"
    assert root.find(".//*[@id='event-label-node-52']") is None
    label = root.find(".//*[@id='event-label-node-3']")
    assert "Talbrücke" in "".join(label.itertext())
    assert "Brücke:" not in "".join(label.itertext())


def test_ford_and_weir_labels_require_osm_names_and_generic_names_flagged(tmp_path):
    model = RiverModel(
        wikidata_id="QEVENTS", name="Ereignistest",
        mouth_node_id=1, source_node_id=2, main_length_km=10,
        main_path=[1, 2],
        events=[RiverEvent(1, 0, "mouth", ""),
                RiverEvent(3, 3, "weir", "Wehr"),
                RiverEvent(2, 10, "source", "")],
        branches=[RiverBranch(
            way_id=20, kind="side_stream", label="Seitenarm",
            junction_node_id=4, junction_km=4, rejoin_node_id=5,
            rejoin_km=8, side="right",
            side_events=[RiverEvent(50, 5, "ford", ""),
                         RiverEvent(51, 6, "weir", "Mühlenwehr"),
                         RiverEvent(52, 7, "ford", "Furt")],
        )],
    )
    output = tmp_path / "events.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='event-node-50']") is not None
    assert root.find(".//*[@id='event-label-node-50']") is None
    assert root.find(".//*[@id='event-label-leader-node-50']") is None
    assert "".join(root.find(".//*[@id='event-label-node-51']").itertext()) == "Mühlenwehr"
    assert "".join(root.find(".//*[@id='event-label-node-52']").itertext()) == "Furt"
    event_label = root.find(".//*[@id='event-label-node-3']")
    assert event_label.get("text-anchor") == "end"
    assert "Wehr — 3.0 km" in "".join(event_label.itertext())

    render_svg(model, output, debug=True)
    debug = output.read_text(encoding="utf-8")
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='event-label-node-50']") is not None
    assert "ⓘ" in "".join(root.find(".//*[@id='event-label-node-50']").itertext())
    assert "QA: name=Furt bezeichnet nur die Objektart" in debug
    assert "QA: name=Wehr bezeichnet nur die Objektart" in debug
    assert "QA: name=Mühlenwehr" not in debug


def test_waterway_links_support_direct_host_and_none_modes(tmp_path):
    model = RiverModel(
        wikidata_id="QMAIN",
        name="Hauptfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=10,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 10, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Nebenfluss",
                junction_node_id=10,
                junction_km=5,
                side="left",
                relation_id=300,
                wikidata_id="QBRANCH",
            )
        ],
    )

    direct_output = tmp_path / "direct.svg"
    render_svg(model, direct_output, waterway_link_mode="direct")
    direct = direct_output.read_text(encoding="utf-8")
    assert 'data-wikidata-id="QMAIN"' in direct
    assert 'data-wikidata-id="QBRANCH"' in direct
    assert 'data-osm-way-id="200"' in direct
    assert 'data-osm-relation-id="300"' in direct
    assert 'data-osm-node-id="1"' in direct
    assert 'data-osm-node-id="2"' in direct
    assert 'class="waterway-link waterway-link-direct"' in direct
    assert 'href="QBRANCH.svg"' in direct
    assert 'id="river-title"' in direct
    direct_root = ET.parse(direct_output).getroot()
    direct_branch = direct_root.find(".//*[@id='branch-way-200']")
    direct_link = direct_branch.find(".//*[@data-svg-href='QBRANCH.svg']")
    assert direct_link.tag == "{http://www.w3.org/2000/svg}a"
    assert direct_link.find(".//*[@id='branch-hitbox-way-200']") is not None
    assert direct_link.find(".//*[@id='branch-label-way-200']") is not None
    assert direct_link.get("tabindex") is None

    host_output = tmp_path / "host.svg"
    render_svg(
        model,
        host_output,
        embedded=True,
        waterway_link_mode="host",
    )
    host = host_output.read_text(encoding="utf-8")
    assert 'data-embedded="true"' in host
    assert 'class="waterway-link waterway-link-host"' in host
    assert 'role="link" tabindex="0"' in host
    assert 'data-svg-href="QBRANCH.svg"' in host
    assert '<a class="waterway-link waterway-link-host"' not in host
    assert 'id="river-title"' not in host
    assert '<title id="document-title">Hauptfluss</title>' in host
    host_root = ET.parse(host_output).getroot()
    host_branch = host_root.find(".//*[@id='branch-way-200']")
    host_link = host_branch.find(".//*[@data-svg-href='QBRANCH.svg']")
    assert host_link.tag == "{http://www.w3.org/2000/svg}g"
    assert host_link.get("role") == "link"
    assert host_link.get("tabindex") == "0"
    assert host_link.find(".//*[@id='branch-hitbox-way-200']") is not None
    assert host_link.find(".//*[@id='branch-label-way-200']") is not None
    assert host_branch.get("tabindex") is None

    none_output = tmp_path / "none.svg"
    render_svg(model, none_output, waterway_link_mode="none")
    unlinked = none_output.read_text(encoding="utf-8")
    assert 'data-waterway-link-mode="none"' in unlinked
    assert 'class="waterway-link' not in unlinked
    assert 'data-svg-href="QBRANCH.svg"' not in unlinked
    assert 'data-wikidata-id="QBRANCH"' in unlinked
    none_root = ET.parse(none_output).getroot()
    none_branch = none_root.find(".//*[@id='branch-way-200']")
    assert none_branch.get("role") == "group"
    assert none_branch.get("tabindex") == "0"
    assert none_branch.find(".//*[@id='branch-hitbox-way-200']") is not None


def test_osm_only_relation_branch_links_to_its_own_diagram(tmp_path):
    model = RiverModel(
        wikidata_id="QMAIN", name="Ecker", mouth_node_id=1,
        source_node_id=2, main_length_km=10, main_path=[1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 10, "source", "")],
        branches=[RiverBranch(
            way_id=200, kind="transfer", label="Eckergraben",
            junction_node_id=10, junction_km=5, side="left",
            relation_id=15704005, river_id="R15704005",
        )],
    )
    output = tmp_path / "Ecker.svg"
    render_svg(model, output, embedded=True, waterway_link_mode="host")
    root = ET.parse(output).getroot()
    branch = root.find(".//*[@id='branch-way-200']")
    assert branch.get("data-osm-relation-id") == "15704005"
    assert branch.get("data-river-id") == "R15704005"
    link = branch.find(".//*[@data-svg-href='R15704005.svg']")
    assert link.get("data-river-id") == "R15704005"
    assert link.get("role") == "link"


def test_terminal_diversion_draws_linked_horizontal_source_and_mouth(tmp_path):
    model = RiverModel(
        wikidata_id="R15704005", name="Eckergraben",
        mouth_node_id=1, source_node_id=2, main_length_km=12,
        main_path=[1, 2], branches=[],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 12, "source", "")],
        mouth_receiver=MouthReceiver("way", 1496235990, "Oker", "river", "right", "Q701512"),
        source_donor=MouthReceiver("relation", 297028, "Ecker", "river", None, "Q1281562", "right"),
        source_kind="diversion",
    )
    output = tmp_path / "R15704005.svg"
    render_svg(model, output, embedded=True, waterway_link_mode="host")
    root = ET.parse(output).getroot()
    assert root.find(".//*[@id='source-donor-line']") is not None
    assert root.find(".//*[@id='mouth-receiver-line']") is not None
    assert root.find(".//*[@id='flow-source-donor']").get("class").find("flow-right") != -1
    source_label = root.find(".//*[@id='event-label-node-2']")
    assert abs(float(source_label.get("x")) - 400) > 90
    source = root.find(".//*[@id='source-donor-relation-297028']")
    assert source.get("data-osm-relation-id") == "297028"
    assert "Ecker" in "".join(source.itertext())
    assert root.find(".//*[@data-svg-href='Q1281562.svg']") is not None


def test_interaction_hitboxes_join_objects_to_their_labels(tmp_path):
    model = RiverModel(
        wikidata_id="QMAIN",
        name="Hauptfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=10,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", "Mündung"),
            RiverEvent(3, 5, "weir", "Mühlenwehr"),
            RiverEvent(2, 10, "source", "Quelle"),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Nebenfluss",
                junction_node_id=20,
                junction_km=4,
                wikidata_id="QBRANCH",
            ),
        ],
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=400,
                kind="pond",
                label="Mühlenteich",
                downstream_node_id=30,
                upstream_node_id=31,
                downstream_km=7,
                upstream_km=8,
            ),
        ],
        mouth_receiver=MouthReceiver(
            object_type="relation",
            osm_id=300,
            name="Untersee",
            kind="lake",
            wikidata_id="QRECEIVER",
        ),
        source_waterbody=MouthReceiver(
            object_type="way",
            osm_id=401,
            name="Oberteich",
            kind="pond",
            wikidata_id="QSOURCE",
        ),
    )
    output = tmp_path / "hitboxes.svg"
    render_svg(model, output, waterway_link_mode="direct")
    root = ET.parse(output).getroot()

    hitbox_ids = {
        "branch-hitbox-way-200",
        "event-hitbox-node-3",
        "passage-hitbox-way-400",
        "mouth-receiver-hitbox",
        "source-waterbody-hitbox",
    }
    for hitbox_id in hitbox_ids:
        hitbox = root.find(f".//*[@id='{hitbox_id}']")
        assert hitbox is not None
        assert "interaction-hitbox" in hitbox.get("class").split()
        assert hitbox.get("aria-hidden") == "true"
        assert "L" in hitbox.get("d")

    branch_link = root.find(".//*[@data-svg-href='QBRANCH.svg']")
    assert branch_link.find(".//*[@id='branch-hitbox-way-200']") is not None
    assert branch_link.find(".//*[@id='branch-label-way-200']") is not None
    receiver_link = root.find(".//*[@data-svg-href='QRECEIVER.svg']")
    assert receiver_link.find(".//*[@id='mouth-receiver-hitbox']") is not None
    source_link = root.find(".//*[@data-svg-href='QSOURCE.svg']")
    assert source_link.find(".//*[@id='source-waterbody-hitbox']") is not None

    svg = output.read_text(encoding="utf-8")
    assert ".interaction-hitbox{" in svg
    assert "pointer-events:stroke" in svg


@pytest.mark.parametrize(
    ("embedded", "link_mode"),
    ((False, "direct"), (True, "host")),
)
def test_connected_waterways_and_water_areas_have_own_accessible_names(
    tmp_path,
    embedded,
    link_mode,
):
    model = RiverModel(
        wikidata_id="QMAIN",
        name="Hauptfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=10,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 10, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Nebenfluss",
                junction_node_id=20,
                junction_km=4,
                wikidata_id="QTRIBUTARY",
            ),
            RiverBranch(
                way_id=201,
                kind="distributary",
                label="Rückkanal",
                junction_node_id=21,
                junction_km=6,
            ),
        ],
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=400,
                kind="pond",
                label="Mühlenteich",
                downstream_node_id=30,
                upstream_node_id=31,
                downstream_km=7,
                upstream_km=8,
            ),
        ],
        mouth_receiver=MouthReceiver(
            object_type="relation",
            osm_id=300,
            name="Untersee",
            kind="lake",
            wikidata_id="QRECEIVER",
        ),
        source_waterbody=MouthReceiver(
            object_type="way",
            osm_id=401,
            name="Oberteich",
            kind="pond",
            wikidata_id="QSOURCE",
        ),
    )
    output = tmp_path / f"accessible-{link_mode}.svg"
    render_svg(
        model,
        output,
        embedded=embedded,
        waterway_link_mode=link_mode,
    )
    root = ET.parse(output).getroot()

    expected_names = {
        "branch-way-200": "Zufluss: Nebenfluss",
        "branch-way-201": "Abfluss: Rückkanal",
        "passage-way-400": "Teich: Mühlenteich",
        "mouth-receiver-relation-300": "See: Untersee",
        "source-waterbody-way-401": "Teich: Oberteich",
    }
    for object_id, expected_name in expected_names.items():
        element = root.find(f".//*[@id='{object_id}']")
        assert element is not None
        assert element.get("aria-label") == expected_name
        assert element.get("role") == "group"
        assert element.find("{http://www.w3.org/2000/svg}title").text == expected_name
        assert element.get("aria-label") != model.name

    links = root.findall(".//*[@data-svg-href]")
    assert {link.get("aria-label") for link in links} == {
        "Zufluss: Nebenfluss",
        "See: Untersee",
        "Teich: Oberteich",
    }
    assert all(link.get("aria-label") != model.name for link in links)


def test_short_side_stream_uses_continuous_rounded_path(tmp_path):
    model = RiverModel(
        wikidata_id="QSHORT",
        name="Kurzer Testfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=201,
                way_ids=[201, 202],
                kind="side_stream",
                label="Kurzer Kanal",
                junction_node_id=10,
                junction_km=50,
                rejoin_node_id=11,
                rejoin_km=51,
                side="left",
            )
        ],
    )
    output = tmp_path / "short-side-stream.svg"
    render_svg(model, output)
    svg = output.read_text()
    assert "branch-side-stream-short" in svg
    assert 'd="M 400 ' in svg
    assert " L 365 " in svg
    assert " C " not in svg
    assert ".branch-side-stream{stroke-linecap:round;stroke-linejoin:round}" in svg


def test_directed_side_stream_has_port_and_spine_chevrons(tmp_path):
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    output = tmp_path / "directed-side-stream.svg"
    render_svg(model, output)
    svg = output.read_text()

    assert 'id="flow-side-stream-way-201-port-0"' in svg
    assert 'id="flow-side-stream-way-201-port-1"' in svg
    assert 'flow-indicator-side-stream-inlet' in svg
    assert 'flow-indicator-side-stream-outlet' in svg
    assert 'id="flow-side-stream-way-201-spine"' in svg
    assert 'flow-indicator-side-stream-spine' in svg


def test_process_outputs(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    json_output = tmp_path / "river.json"
    svg_output = tmp_path / "river.svg"
    process("QTEST", dataset, json_output, svg_output)

    data = json.loads(json_output.read_text())
    assert data["wikidata_id"] == "QTEST"
    assert data["mouth_receiver"]["name"] == "Testarm"
    metadata = {
        (record["object_type"], record["osm_id"]): record
        for record in data["metadata"]["osm_objects"]
    }
    assert metadata[("relation", 900)] == {
        "object_type": "relation",
        "osm_id": 900,
        "roles": ["main"],
        "tags": {
            "type": "waterway",
            "waterway": "river",
            "wikidata": "QTEST",
            "name": "Testfluss",
        },
    }
    assert metadata[("way", 100)]["roles"] == ["main"]
    assert metadata[("way", 200)]["roles"] == ["branch"]
    assert metadata[("node", 2)]["roles"] == ["branch_junction", "event"]
    assert metadata[("way", 300)]["roles"] == ["mouth_receiver"]

    svg = svg_output.read_text()
    assert '<svg id="riverfahrplan"' in svg
    assert '<title id="document-title">Testfluss</title>' in svg
    assert 'viewBox="0 0 800 ' in svg
    assert 'id="legend"' not in svg
    assert '<text id="river-title" class="title" x="400" y="48" text-anchor="middle">' in svg
    assert "Testbach —" in svg
    assert "Testwehr" in svg
    assert "Wehr: Testwehr" not in svg
    assert "Flusskilometer entlang" not in svg
    assert "flow-marker" not in svg
    assert "marker-end" not in svg
    assert "branch-tributary" in svg
    assert "event-weir" in svg
    assert "mouth-receiver-label" in svg
    assert "Testarm" in svg
    assert "Quelle / oberes Ende" not in svg

    # Branch water lines are rendered first, the main stem covers their ends,
    # and event symbols remain on top of both waterway layers.
    assert svg.index('id="branch-path-way-200"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-2"')
    assert 'd="M 325 ' in svg and ' L 400 ' in svg

    # The second color is clipped to the full waterway width. Its dash lengths
    # and both colors are editable in CSS, without a separate border stroke.
    assert '.river,.branch,.mouth-receiver-line{stroke:var(--flow-main);' in svg
    assert '.river{stroke-width:10}' in svg
    assert '.branch{stroke-width:5;' in svg
    assert '.mouth-receiver-line{stroke-width:8}' in svg
    assert '--water-area-fill-opacity:.5' in svg
    assert '--water-area-stroke-opacity:1' in svg
    assert '--water-area-stroke-width:1' in svg
    assert 'fill-opacity:var(--water-area-fill-opacity)' in svg
    assert 'stroke-width:var(--water-area-stroke-width)' in svg
    assert '.flow-chevron{fill:var(--flow-chevron);stroke:none}' in svg
    assert 'id="flow-main-stem"' in svg
    assert 'class="flow-chevron"' in svg
    assert "skewY" not in svg
    assert 'flow-chevron-shape' not in svg
    assert 'flow-chevron-down' not in svg
    assert 'id="flow-branch-way-200"' in svg
    # Testbach is a left-side tributary, therefore it flows right toward the stem.
    assert 'id="flow-branch-way-200" class="flow-indicator flow-indicator-horizontal flow-right' in svg
    # Testarm starts at this port without another inflow: continue downstream.
    assert data["mouth_receiver"]["connection_kind"] == "continuation"
    assert 'class="mouth-receiver receiver-continuation"' in svg
    assert 'id="flow-mouth-receiver"' in svg
    assert 'rotate(90.0000)' in svg
    assert "skewX" not in svg
    assert '.flow-indicator-main-stem{display:none}' in svg

    # Event group classes must not reuse symbol classes, otherwise SVG stroke
    # properties leak into text and make labels look artificially bold.
    assert 'class="event event-object event-object-weir"' in svg
    assert 'class="event event-weir"' not in svg
    assert "text{font-family:sans-serif;fill:#111;font-weight:normal;stroke:none}" in svg

    # A vertical continuation puts zero kilometres beside the endpoint.
    assert 'class="event-label event-label-mouth"' in svg
    assert 'text-anchor="end">0.0 km</text>' in svg

    assert "https://www.openstreetmap.org/way/200" not in svg
    assert "https://www.openstreetmap.org/node/2" not in svg


def test_default_and_custom_stylesheets_are_embedded(tmp_path):
    assert DEFAULT_STYLESHEET.is_file()
    assert ".flow-chevron" in DEFAULT_STYLESHEET.read_text(encoding="utf-8")

    custom = tmp_path / "custom.css"
    custom.write_text(".river{stroke:#123456}\n", encoding="utf-8")
    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "custom-style.svg"
    process(
        "QTEST",
        dataset,
        tmp_path / "custom-style.json",
        output,
        stylesheet_path=custom,
    )
    svg = output.read_text()
    assert "<style>\n.river{stroke:#123456}\n\n</style>" in svg
    assert ".flow-chevron-band" not in svg


def test_external_stylesheet_is_referenced_instead_of_embedded(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "referenced-style.svg"
    reference = "https://example.org/river.css?theme=blue&width=compact"
    process(
        "QTEST",
        dataset,
        tmp_path / "referenced-style.json",
        output,
        stylesheet_reference=reference,
    )
    svg = output.read_text()
    assert (
        '<?xml-stylesheet type="text/css" '
        'href="https://example.org/river.css?theme=blue&amp;width=compact"?>'
    ) in svg
    assert "<style>" not in svg


def test_renderer_rejects_two_stylesheet_modes(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    with pytest.raises(ValueError, match="schließen sich gegenseitig aus"):
        render_svg(
            model,
            tmp_path / "invalid.svg",
            stylesheet_path=tmp_path / "custom.css",
            stylesheet_reference="river.css",
        )


def test_wide_layout_preset_preserves_original_dimensions(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    output = tmp_path / "wide.svg"
    render_svg(model, output, layout_preset="wide")
    svg = output.read_text()

    assert 'viewBox="0 0 1500 ' in svg
    assert '<text id="river-title" class="title" x="750"' in svg
    assert 'd="M 600 ' in svg and ' L 750 ' in svg


def test_uniform_vertical_scale_is_default_and_proportional_remains_available(tmp_path):
    model = RiverModel(
        wikidata_id="QSCALE",
        name="Skalierungstest",
        mouth_node_id=1,
        source_node_id=4,
        main_length_km=100,
        main_path=[1, 2, 3, 4],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 2, "weir", "Nahes Wehr"),
            RiverEvent(4, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Testbach",
                junction_node_id=3,
                junction_km=10,
                side="left",
            )
        ],
    )

    uniform_output = tmp_path / "uniform.svg"
    render_svg(model, uniform_output)
    uniform = uniform_output.read_text(encoding="utf-8")
    assert 'data-vertical-scale="uniform"' in uniform
    assert 'id="event-symbol-node-1" class="event-symbol event-mouth' in uniform
    assert 'cy="400.00"' in uniform
    assert 'id="event-symbol-node-2" class="event-symbol event-weir' in uniform
    assert 'transform="translate(400 300.00)"' in uniform
    assert 'd="M 325 200.00 L 400 200.00"' in uniform
    assert 'id="event-symbol-node-4" class="event-symbol event-source' in uniform
    assert 'cy="100.00"' in uniform

    proportional_output = tmp_path / "proportional.svg"
    render_svg(model, proportional_output, vertical_scale="proportional")
    proportional = proportional_output.read_text(encoding="utf-8")
    assert 'data-vertical-scale="proportional"' in proportional
    assert 'cy="1000.00"' in proportional
    assert 'transform="translate(400 982.00)"' in proportional
    assert 'd="M 325 910.00 L 400 910.00"' in proportional
    assert 'cy="100.00"' in proportional


def test_unknown_vertical_scale_is_rejected(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    with pytest.raises(ValueError, match="Unbekannte vertikale Skalierung"):
        render_svg(model, tmp_path / "invalid-scale.svg", vertical_scale="geographic")


def test_legend_is_opt_in(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    svg_output = tmp_path / "river-with-legend.svg"
    process(
        "QTEST",
        dataset,
        tmp_path / "river.json",
        svg_output,
        legend=True,
    )
    svg = svg_output.read_text()
    assert 'id="legend"' in svg
    assert "Legende" in svg


def test_waterway_event_pictograms_are_distinct_and_reused_in_legend():
    from types import SimpleNamespace
    from xml.etree import ElementTree

    from riverfahrplan.svg_renderer import _event_symbol, _legend_symbol

    kinds = (
        "waterfall",
        "weir",
        "ford",
        "bridge",
        "dam",
        "aqueduct",
        "air_shaft",
        "mine_shaft",
    )
    drawings = set()
    for kind in kinds:
        event = SimpleNamespace(kind=kind, node_id=20, object_type="node", osm_id=20)
        symbol = ElementTree.fromstring(_event_symbol(event, 400, 100))
        legend = ElementTree.fromstring(_legend_symbol(kind, 10, 10))
        assert symbol.attrib["id"] == "event-symbol-node-20"
        assert symbol.find("title") is not None
        assert symbol.find("circle[@class='symbol-backdrop']") is not None
        assert [node.attrib.get("class") for node in symbol] == [
            node.attrib.get("class") for node in legend
        ]
        drawing = tuple(
            (node.tag, tuple(sorted(node.attrib.items())))
            for node in symbol if node.tag != "title" and node.attrib.get("class") != "symbol-backdrop"
        )
        drawings.add(drawing)
    assert len(drawings) == len(kinds)


def test_debug_output_links_only_osm_ids(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    svg_output = tmp_path / "debug.svg"
    process("QTEST", dataset, tmp_path / "river.json", svg_output, debug=True)
    svg = svg_output.read_text()

    assert "OSM way 200" in svg
    assert "OSM node 2" in svg
    assert "waterway=stream" in svg
    assert 'href="https://www.openstreetmap.org/way/200"' in svg
    assert 'href="https://www.openstreetmap.org/node/2"' in svg
    assert '<a class="debug-link debug-way-link"' in svg
    assert '<a class="debug-link debug-node-link"' in svg
    assert '<a href="https://www.openstreetmap.org/way/200"' not in svg

    # Compact labels contain only an info trigger. Full metadata lives in
    # pure-SVG :target cards above the drawing and remains individually linked.
    assert 'href="#debug-card-branch-way-200"' in svg
    assert 'id="debug-card-branch-way-200" class="debug-card"' in svg
    assert 'id="debug-card-event-node-1" class="debug-card"' in svg
    assert '.debug-card:target{display:inline;pointer-events:all}' in svg
    assert 'class="debug-card-close" href="#"' in svg
    assert 'id="debug-card-layer"' in svg
    branch_label = svg.split('id="branch-label-way-200"', 1)[1].split("</text>", 1)[0]
    assert "OSM way 200" not in branch_label
    assert "ⓘ" in branch_label
    assert "OSM node 1" in svg
    assert "OSM way 300" in svg


def test_direction_palette_matches_standing_water_and_web():
    from pathlib import Path
    root = Path(__file__).parents[1] / 'src/riverfahrplan'
    river = (root/'styles/default.css').read_text()
    web = (root/'resources/web/app.css').read_text()
    lake = (root/'waterbody_radial.py').read_text()
    for color in ('#087ea0','#21875b','#b76814','#52cbe7','#83dbab','#ffc26d','#12232e'):
        assert color in river and color in web and color in lake
    for selector in ('branch-tributary','branch-distributary','source-donor-line','transfer-source','transfer-destination'):
        assert selector in river and selector in web


def unnamed_water_area_model():
    return RiverModel(
        "Q1", "Testfluss", 1, 2, 10., [1, 2],
        events=[RiverEvent(1, 0, "mouth", ""), RiverEvent(2, 10, "source", "")],
        branches=[RiverBranch(90, "distributary", "Ausleitung", 7, 4.05, side="right")],
        passages=[
            RiverPassage("way", 60, "basin", None, 6, 7, 4., 4.05),
            RiverPassage("way", 61, "reservoir", None, 8, 9, 6., 8.),
            RiverPassage("way", 62, "lake", "Mühlenteich", 10, 11, 2., 3.),
        ],
        source_waterbody=MouthReceiver("way", 63, None, "pond"),
        mouth_receiver=MouthReceiver("relation", 64, None, "lake"),
    )


@pytest.mark.parametrize("preset", ["compact", "wide", "metro"])
@pytest.mark.parametrize("debug", [False, True])
def test_unnamed_water_areas_are_events_with_existing_connections(tmp_path, preset, debug):
    output = tmp_path / "unnamed-water.svg"
    render_svg(unnamed_water_area_model(), output, layout_preset=preset, debug=debug, legend=True)
    root = ET.parse(output).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    def check_water_symbol(symbol):
        assert symbol.get("class") == "event-symbol event-waterbody"
        assert symbol.find(f"{ns}circle[@class='symbol-backdrop']").get("r") == "12"
        waves = symbol.find(f"{ns}path[@class='symbol-water']")
        assert waves.get("d").count("Q ") == 3

    stem = root.find(".//*[@id='main-stem']")
    event_layer = root.find(".//*[@id='event-layer']")
    assert list(root).index(root.find(".//*[@id='main-stem-layer']")) < list(root).index(event_layer)
    for osm_id, title in [(60, "Becken"), (61, "Stausee")]:
        passage = event_layer.find(f"./*[@id='passage-way-{osm_id}']")
        assert passage.get("data-osm-way-id") == str(osm_id)
        assert passage.findtext(ns + "title") == title
        shape = passage.find(f"{ns}g[@class='passage-event']")
        assert len(shape) == 1
        symbol = shape[0]
        check_water_symbol(symbol)
        symbol_x, _ = symbol.get("transform").removeprefix("translate(").removesuffix(")").split()
        assert float(symbol_x) == float(stem.get("x1"))
        label = passage.find(ns + "text")
        if debug:
            assert not (label.text or "").strip()
            assert "ⓘ" in "".join(label.itertext())
        else:
            assert label is None
    passage_layer = root.find(".//*[@id='passage-layer']")
    assert passage_layer.find("./*[@id='passage-way-62']").find(ns + "rect") is not None
    assert root.find(".//*[@id='branch-way-90']") is not None
    for shape_id in ["source-waterbody-shape", "mouth-receiver-shape"]:
        shape = root.find(f".//*[@id='{shape_id}']")
        check_water_symbol(shape)
    legend = root.find(".//*[@id='legend']")
    symbols = legend.findall(f"{ns}g[@class='event-symbol event-waterbody']")
    assert len(symbols) == 4
    for symbol in symbols:
        check_water_symbol(symbol)
    for event in ["event-node-1", "event-node-2"]:
        assert root.find(f".//*[@id='{event}']") is not None


@pytest.mark.parametrize("preset", ["compact", "wide", "metro"])
def test_unlabelled_water_events_share_the_uniform_event_grid(tmp_path, preset):
    model = RiverModel(
        "Q1", "Testfluss", 1, 2, 10., [1, 2],
        events=[
            RiverEvent(1, 0., "mouth", ""), RiverEvent(2, 10., "source", ""),
            RiverEvent(3, 2., "weir", ""), RiverEvent(4, 6., "weir", ""),
        ],
        passages=[
            RiverPassage("way", 60, "basin", None, 6, 7, 3., 5.),
            RiverPassage("way", 61, "pond", None, 8, 9, 7., 9.),
        ],
    )
    output = tmp_path / "uniform-water-events.svg"
    render_svg(model, output, layout_preset=preset)
    root = ET.parse(output).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    event_y = []
    for object_id in ["event-symbol-node-3", "passage-way-60", "event-symbol-node-4", "passage-way-61"]:
        element = root.find(f".//*[@id='{object_id}']")
        if object_id.startswith("passage-"):
            element = element.find(f".//{ns}g[@class='event-symbol event-waterbody']")
        _, y = element.get("transform").removeprefix("translate(").removesuffix(")").split()
        event_y.append(float(y))
    gaps = [a - b for a, b in zip(event_y, event_y[1:])]
    assert gaps[0] > 0
    assert gaps == pytest.approx([gaps[0]] * 3, abs=0.02)
