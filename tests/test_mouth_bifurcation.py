"""Directed downstream splits use outgoing terminals, without a false crossbar."""
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan import endpoint_connections, hydrology
from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, render_svg


def split_dataset(case="split"):
    nodes = {i: OsmNode(i, x, y) for i, (x, y) in enumerate(
        [(0, 1), (0, 0), (0, -1), (1, -1), (-1, 0), (1, 0)], 1)}
    ways = {10: OsmWay(10, [1, 2], {"waterway": "stream", "name": "Oberlauf"}),
            20: OsmWay(20, [2, 3], {"waterway": "stream", "name": "Unterlauf A", "wikidata": "Q101"})}
    if case != "single":
        paths = {"split": [2, 4], "incoming": [4, 2], "through": [4, 2, 6],
                 "repeated": [2, 4, 2, 6], "degenerate": [2], "pressure_inflow": [4, 2]}
        ways[30] = OsmWay(30, paths.get(case, [2, 4]), {
            "waterway": "pressurised" if case == "pressure_inflow" else "stream",
            "name": "Unterlauf B", "wikidata": "Q102"})
    if case == "three":
        ways[40] = OsmWay(40, [2, 5], {"waterway": "ditch", "name": "Dritter Abfluss"})
    return OsmDataset(nodes=nodes, ways=ways), SimpleNamespace(main_way_ids={10}), [2, 1]


def select(case, backend="python", command=None):
    ds, result, path = split_dataset(case)
    return endpoint_connections.select_connection(ds, result, path, None, None, "mouth",
        backend=backend, rust_command=command,
        reference=lambda: hydrology._find_mouth_connection_python(ds, result, path))


def split_model():
    receiver = select("split")
    return RiverModel("QTEST", "Oberlauf", 2, 1, 1, [2, 1], mouth_receiver=receiver,
        events=[RiverEvent(2, 0, "mouth", ""), RiverEvent(1, 1, "source", "")],
        branches=[RiverBranch(20, "transfer", "Unterlauf A", 2, 0, side="left", way_ids=[20],
                              path_node_ids=[2, 3], transfer_role="source", wikidata_id="Q101"),
                  RiverBranch(30, "transfer", "Unterlauf B", 2, 0, side="right", way_ids=[30],
                              path_node_ids=[2, 4], transfer_role="source", wikidata_id="Q102")])


@pytest.mark.parametrize("case", ["single", "split", "three", "incoming", "through", "repeated", "degenerate", "pressure_inflow"])
def test_only_directed_outgoing_ports_are_a_continuation(case):
    ds, result, path = split_dataset(case)
    before = deepcopy(ds.to_overpass_json())
    receiver = hydrology._find_mouth_connection_python(ds, result, path)
    assert receiver.osm_id == 20
    assert receiver.connection_kind == ("continuation" if case in {"single", "split", "three"} else None)
    assert ds.to_overpass_json() == before


@pytest.mark.parametrize("case", ["split", "three"])
def test_native_provenance_accepts_a_directed_split(case, monkeypatch):
    receiver = asdict(select(case))
    receiver["metadata_relation_id"] = None
    monkeypatch.setattr(endpoint_connections, "_run", lambda *a, decoder, **kw:
                        decoder({"schema_version": 1, "receiver": receiver}))
    assert select(case, "rust", "mock").connection_kind == "continuation"


@pytest.mark.parametrize("case", ["incoming", "through", "repeated", "degenerate", "pressure_inflow"])
def test_native_provenance_rejects_a_false_continuation(case, monkeypatch):
    receiver = asdict(select(case))
    receiver.update(connection_kind="continuation", metadata_relation_id=None)
    monkeypatch.setattr(endpoint_connections, "_run", lambda *a, decoder, **kw:
                        decoder({"schema_version": 1, "receiver": receiver}))
    with pytest.raises(ValueError, match="provenance"):
        select(case, "rust", "mock")


@pytest.mark.parametrize("preset", list(SVG_LAYOUT_PRESETS))
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
def test_split_keeps_both_outlets_and_no_upstream_receiver_half(tmp_path, preset, scale):
    model = split_model()
    original = deepcopy(model.as_dict())
    output = tmp_path / "split.svg"
    render_svg(model, output, layout_preset=preset, vertical_scale=scale, waterway_link_mode="host")
    root = ET.parse(output).getroot()
    line = root.find(".//*[@id='mouth-receiver-line']").get("d").split()
    assert line[1] == line[4] and float(line[5]) > float(line[2])
    assert root.find(".//*[@id='branch-path-way-20']") is None  # represented by the terminal
    assert root.find(".//*[@id='branch-path-way-30']") is not None
    assert 'data-wikidata-id="Q101"' in output.read_text()
    assert 'data-wikidata-id="Q102"' in output.read_text()
    assert model.as_dict() == original


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("scale", ["uniform", "proportional"])
@pytest.mark.parametrize("third", [False, True])
def test_continuation_label_clears_both_outlet_labels(side, scale, third):
    from riverfahrplan import metro_layout as metro
    from riverfahrplan.svg_renderer import _build_render_plan
    model = split_model()
    model.branches[1].side = side
    if third:
        model.branches.append(RiverBranch(40, "distributary", "Dritter Abfluss", 2, 0,
            side="left" if side == "right" else "right", path_node_ids=[2, 5]))
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS["metro"], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale=scale)
    key = ("receiver",)
    lx, ly = plan.label_x_positions[key], plan.label_positions[key]
    sign = -1 if lx < plan.x else 1
    box = metro.text_box(lx, ly, 0, sign, [model.mouth_receiver.name])
    assert box[0] >= 16 and box[2] <= plan.width - 16
    assert not any(metro.overlaps(box, label.box) for label in plan.metro_labels.values() if label.lines)
    if not third:
        assert sign == (1 if side == "left" else -1)
