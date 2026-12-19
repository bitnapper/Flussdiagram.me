from pathlib import Path
from xml.etree import ElementTree
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.osm import OsmDataset
from native_test_api import render_svg
from flussdiagramme.model import RiverModel

def test_long_tunnel_and_short_culvert(tmp_path):
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        *({"type": "node", "id": i, "lon": 10, "lat": 50 + i * 0.003}
          for i in range(1, 8)),
        {"type": "node", "id": 8, "lon": 10.004, "lat": 50.009},
        {"type": "node", "id": 9, "lon": 10.0001, "lat": 50.01195},
        {"type": "way", "id": 10, "nodes": [7, 6, 5, 4],
         "tags": {"waterway": "river", "wikidata": "Q1", "name": "Fluss"}},
        {"type": "way", "id": 11, "nodes": [4, 3],
         "tags": {"waterway": "river", "wikidata": "Q1", "tunnel": "yes"}},
        {"type": "way", "id": 12, "nodes": [3, 2, 1],
         "tags": {"waterway": "river", "wikidata": "Q1"}},
        {"type": "way", "id": 13, "nodes": [8, 4],
         "tags": {"waterway": "stream", "name": "Tunnelbach", "tunnel": "yes"}},
        {"type": "way", "id": 14, "nodes": [9, 4],
         "tags": {"waterway": "stream", "name": "Kurz", "tunnel": "culvert"}},
    ]})
    result = build_graph(dataset, "Q1")
    model = build_river_model(dataset, result, "Q1")
    assert len(model.metadata["underground_main_sections"]) == 1
    assert next(branch for branch in model.branches if branch.way_id == 13).underground
    assert not next(branch for branch in model.branches if branch.way_id == 14).underground
    output = tmp_path / "river.svg"
    render_svg(model, output)
    svg = output.read_text(encoding="utf-8")
    assert 'id="underground-main-0"' in svg
    assert 'id="underground-branch-way-13"' in svg
    assert 'id="underground-branch-way-14"' not in svg

def test_long_culvert_is_not_an_underground_section():
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": 1, "lon": 10, "lat": 50.000},
        {"type": "node", "id": 2, "lon": 10, "lat": 50.003},
        {"type": "node", "id": 3, "lon": 10, "lat": 50.006},
        {"type": "node", "id": 4, "lon": 10, "lat": 50.009},
        {"type": "way", "id": 10, "nodes": [4, 3], "tags": {
            "waterway": "river", "wikidata": "Q1", "name": "Fluss",
        }},
        {"type": "way", "id": 11, "nodes": [3, 2, 1], "tags": {
            "waterway": "river", "wikidata": "Q1", "tunnel": "culvert",
            "covered": "yes", "location": "underground",
        }},
    ]})

    model = build_river_model(dataset, build_graph(dataset, "Q1"), "Q1")
    assert model.metadata["underground_main_sections"] == []

def test_direct_tributary_uses_long_tunnel_run_from_waterway_relation(tmp_path):
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        *({"type": "node", "id": i, "lon": 10, "lat": 50 + i * 0.003}
          for i in range(1, 9)),
        {"type": "node", "id": 104, "lon": 10.003, "lat": 50.009},
        {"type": "node", "id": 105, "lon": 10.006, "lat": 50.012},
        {"type": "node", "id": 106, "lon": 10.009, "lat": 50.015},
        {"type": "way", "id": 10, "nodes": [8, 7, 6, 5, 4, 3, 2, 1],
         "tags": {"waterway": "river", "wikidata": "Q1", "name": "Fluss"}},
        {"type": "way", "id": 20, "nodes": [104, 3],
         "tags": {"waterway": "ditch"}},
        {"type": "way", "id": 21, "nodes": [106, 105, 104],
         "tags": {"waterway": "canal", "tunnel": "yes"}},
        {"type": "relation", "id": 3409489, "members": [
            {"type": "way", "ref": 21, "role": "main_stream"},
            {"type": "way", "ref": 20, "role": "main_stream"},
        ], "tags": {
            "type": "waterway", "waterway": "canal",
            "name": "Stollen", "wikidata": "Q2",
        }},
    ]})

    model = build_river_model(dataset, build_graph(dataset, "Q1"), "Q1")
    branch = next(item for item in model.branches if item.relation_id == 3409489)
    assert branch.way_id == 20
    assert branch.underground

    output = tmp_path / "river.svg"
    render_svg(model, output)
    svg = output.read_text(encoding="utf-8")
    assert 'id="underground-branch-way-20"' in svg
