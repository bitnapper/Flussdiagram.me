import json
from pathlib import Path

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pipeline import process
from riverfahrplan.qa import collect_osm_qa_findings


def dataset():
    value = OsmDataset()
    value.merge_json(json.loads((Path(__file__).parent / "fixtures/graph_contract_edges.json").read_text()))
    return value


def model(value):
    graph = build_graph(value, "R100")
    return graph, build_river_model(value, graph, "R100")


def test_missing_segment_is_not_replaced_by_another_ways_edge():
    value = dataset()
    raw = value.to_overpass_json()
    graph, actual = model(value)
    branch = next(b for b in actual.branches if b.way_id == 13)
    assert branch.kind == "waterway_contact"
    assert branch.rejoin_node_id is None
    assert branch.connections == []
    assert branch.path_node_ids == [2, 999, 4]
    assert graph.graph.has_edge(2, 4)  # Another Way's edge must not bridge the gap.
    assert 13 not in graph.graph[2][4]["way_ids"]
    finding = next(f for f in collect_osm_qa_findings(value, graph, actual)
                   if f.code == "incomplete_side_stream_path")
    assert finding.severity == "error"
    assert finding.osm_id == 13
    assert finding.details["node_ids"] == [999]
    assert finding.details["missing_segments"] == [[2, 999], [999, 4]]
    assert value.to_overpass_json() == raw
    del value.ways[13]
    _, clean = model(value)
    assert actual.main_path == clean.main_path
    assert actual.main_length_km == clean.main_length_km
    assert actual.events == clean.events


def test_repeated_adjacent_nodes_keep_the_valid_route_and_original_osm():
    value = dataset()
    value.ways[13].node_ids = [2, 2, 2, 4]
    raw = value.to_overpass_json()
    _, actual = model(value)
    branch = next(b for b in actual.branches if b.way_id == 13)
    assert branch.kind == "side_stream"
    assert branch.path_node_ids == [2, 4]
    assert "incomplete_side_stream_paths" not in actual.metadata
    assert value.to_overpass_json() == raw
    value.ways[13].node_ids = [2, 4]
    _, clean = model(value)
    assert actual.as_dict() == clean.as_dict()


def test_incomplete_mouth_contact_keeps_qa_even_when_label_is_suppressed():
    value = dataset()
    value.ways[13].node_ids = [5, 999, 9007199254740993]
    graph, actual = model(value)
    assert 13 in actual.metadata["suppressed_mouth_way_ids"]
    assert any(f.osm_id == 13 and f.code == "incomplete_side_stream_path"
               for f in collect_osm_qa_findings(value, graph, actual))


def test_non_adjacent_visits_are_not_deduplicated():
    value = dataset()
    value.ways[13].node_ids = [2, 4, 2, 4]
    _, actual = model(value)
    branch = next(b for b in actual.branches if b.way_id == 13)
    assert branch.path_node_ids == [2, 4, 2, 4]


@pytest.mark.parametrize("layout", ["compact", "wide", "metro"])
def test_incomplete_route_renders_and_exports_diagnostics(tmp_path, layout):
    value = dataset()
    process("R100", value, tmp_path / "river.json", tmp_path / "river.svg",
            geojson_path=tmp_path / "river.geojson", layout_preset=layout)
    saved = json.loads((tmp_path / "river.json").read_text())
    assert any(f["code"] == "incomplete_side_stream_path" and f["severity"] == "error"
               for f in saved["metadata"]["qa_findings"])
    assert (tmp_path / "river.svg").is_file()
    assert (tmp_path / "river.geojson").is_file()
