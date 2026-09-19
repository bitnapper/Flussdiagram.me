from pathlib import Path

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset
from riverfahrplan.svg_renderer import render_svg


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
