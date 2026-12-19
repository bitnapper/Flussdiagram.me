import json
from pathlib import Path
from xml.etree import ElementTree
import networkx as nx
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.model import (
    MouthReceiver,
    RiverBranch,
    RiverEvent,
    RiverModel,
    RiverPassage,
)
from native_test_api import process
from native_test_api import collect_osm_qa_findings
from native_test_api import render_svg
FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"

def _linear_feature_fixture(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    main_way = next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 100
    )
    main_way["nodes"] = [3, 6, 2, 1]
    data["elements"].extend(
        [
            {"type": "node", "id": 6, "lon": 10.0, "lat": 50.019},
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.0195},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.0195},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 6, 31, 3],
                "tags": {"waterway": "dam", "name": "Vorstaumauer"},
            },
            {
                "type": "way",
                "id": 600,
                "nodes": [2, 30, 6, 31, 2],
                "tags": {
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Vorsperre",
                },
            },
        ]
    )
    fixture = tmp_path / "linear-features.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    return fixture

def test_nested_passages_use_narrower_inner_shape(tmp_path):
    model = RiverModel(
        wikidata_id="QNESTED",
        name="Verschachtelter Testfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        passages=[
            RiverPassage(
                object_type="relation",
                osm_id=800,
                kind="reservoir",
                label="Außenspeicher",
                downstream_node_id=10,
                upstream_node_id=13,
                downstream_km=20,
                upstream_km=80,
            ),
            RiverPassage(
                object_type="way",
                osm_id=801,
                kind="pond",
                label="Innenteich",
                downstream_node_id=11,
                upstream_node_id=12,
                downstream_km=30,
                upstream_km=70,
            ),
        ],
    )
    output = tmp_path / "nested-passages.svg"
    render_svg(model, output)
    svg = output.read_text(encoding="utf-8")

    outer = svg.split('id="passage-relation-800"', 1)[1].split("</g>", 1)[0]
    inner = svg.split('id="passage-way-801"', 1)[1].split("</g>", 1)[0]
    assert 'data-osm-relation-id="800"' in outer
    assert 'data-osm-way-id="801"' in inner
    assert 'passage-depth-0' in outer
    assert 'width="74.00"' in outer
    assert 'passage-depth-1' in inner
    assert 'width="60.00"' in inner

def _source_formation_data(first_headwater_name="Kleine Oker"):
    return {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.010},
            {"type": "node", "id": 3, "lon": 9.99, "lat": 50.020},
            {"type": "node", "id": 4, "lon": 10.01, "lat": 50.020},
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Oker"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [3, 2],
                "tags": {"waterway": "stream", "name": first_headwater_name},
            },
            {
                "type": "way",
                "id": 300,
                "nodes": [4, 2],
                "tags": {"waterway": "river", "name": "Große Oker"},
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "name": "Oker",
                    "wikidata": "QOKER",
                },
                "members": [{"type": "way", "ref": 100, "role": "main_stream"}],
            },
            {
                "type": "relation",
                "id": 901,
                "tags": {
                    "type": "waterway",
                    "waterway": "stream",
                    "name": first_headwater_name,
                    "wikidata": "QSMALL",
                    "destination": "Oker",
                },
                "members": [{"type": "way", "ref": 200, "role": "main_stream"}],
            },
            {
                "type": "relation",
                "id": 902,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "name": "Große Oker",
                    "wikidata": "QBIG",
                    "destination": "Oker",
                },
                "members": [{"type": "way", "ref": 300, "role": "main_stream"}],
            },
        ]
    }

def _side_path_test_graph(routes):
    graph = nx.DiGraph()
    for way_id, nodes in enumerate(routes, start=1000):
        for first, second in zip(nodes, nodes[1:]):
            graph.add_edge(first, second, length_m=1, way_ids={way_id})
    return graph
