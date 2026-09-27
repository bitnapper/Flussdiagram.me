import json
from pathlib import Path
from xml.etree import ElementTree

import networkx as nx
import pytest

from riverfahrplan.graph import build_graph, determine_main_way_ids
from riverfahrplan.geojson import river_geojson
from riverfahrplan.hydrology import (
    build_river_model,
    classify_branch,
)
from riverfahrplan.model import (
    RiverEvent,
    RiverModel,
    RiverPassage,
)
from riverfahrplan.pipeline import (
    load_dataset_file,
    process,
    side_stream_relation_ids,
)
from riverfahrplan.qa import collect_osm_qa_findings
from riverfahrplan.side_networks import (
    _directed_side_paths,
    directed_side_stream_connections,
)
from riverfahrplan.svg_renderer import render_svg

FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"


def test_graph_and_model():
    dataset = load_dataset_file(FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.mouth_node_id == 1
    assert model.source_node_id == 3
    assert model.main_length_km > 2

    events = {event.node_id: event for event in model.events}
    assert events[2].kind == "weir"
    assert events[2].label == "Testwehr"
    assert all("Verzweigung" not in event.label for event in model.events)

    branches = {branch.label: branch for branch in model.branches if branch.label}
    assert branches["Testbach"].kind == "tributary"
    assert branches["Testbach"].side == "left"

    assert model.mouth_receiver is not None
    assert model.mouth_receiver.object_type == "way"
    assert model.mouth_receiver.osm_id == 300
    assert model.mouth_receiver.name == "Testarm"
    assert model.mouth_receiver.kind == "river"
    assert model.mouth_receiver.bank == "left"
    assert model.mouth_receiver.wikidata_id is None
    assert 300 in model.metadata["suppressed_mouth_way_ids"]
    assert all(branch.way_id != 300 for branch in model.branches)
    assert model.source is not None
    assert model.source.kind == "point"
    assert model.source.object_type == "node"
    assert model.source.osm_id == 3


def test_named_spring_is_preserved_in_neutral_source_model():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[3].tags.update(
        {"natural": "spring", "name": "Odersprung", "wikidata": "QSOURCE"}
    )

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source is not None
    assert model.source.kind == "spring"
    assert model.source.object_type == "node"
    assert model.source.osm_id == 3
    assert model.source.name == "Odersprung"
    assert model.source.subtype == "spring"
    assert model.source.wikidata_id == "QSOURCE"
    restored = RiverModel.from_dict(model.as_dict())
    assert restored.source == model.source


def test_member_way_air_shaft_is_rendered_when_disused(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    node_type = type(dataset.nodes[1])
    dataset.nodes[50] = node_type(
        50,
        10.001,
        50.015,
        {
            "man_made": "mineshaft",
            "mineshaft_type": "air",
            "disused": "yes",
        },
    )
    dataset.ways[100].node_ids.insert(1, 50)

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    shaft = next(event for event in model.events if event.osm_id == 50)
    assert shaft.kind == "air_shaft"
    assert shaft.label == ""
    assert shaft.match_method is None
    assert 0 < shaft.km < model.main_length_km

    output = tmp_path / "air-shaft.svg"
    render_svg(model, output)
    svg = output.read_text(encoding="utf-8")
    assert 'class="event event-object event-object-air_shaft"' in svg
    assert 'id="event-symbol-node-50" class="event-symbol event-air_shaft' in svg
    assert "Luftschacht" in svg

    feature = next(
        item
        for item in river_geojson(model, dataset)["features"]
        if item["id"] == "diagram-event-node-50"
    )
    assert feature["properties"]["kind"] == "air_shaft"
    assert feature["geometry"] == {
        "type": "Point",
        "coordinates": [10.001, 50.015],
    }


def test_other_mineshaft_type_is_kept_as_generic_shaft():
    dataset = load_dataset_file(FIXTURE)
    node_type = type(dataset.nodes[1])
    dataset.nodes[50] = node_type(
        50,
        10.0,
        50.015,
        {
            "man_made": "mineshaft",
            "mineshaft_type": "access",
        },
    )
    dataset.ways[100].node_ids.insert(1, 50)

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    shaft = next(event for event in model.events if event.osm_id == 50)
    assert shaft.kind == "mine_shaft"


def test_direct_relation_mineshaft_node_remains_supported_by_projection():
    dataset = load_dataset_file(FIXTURE)
    node_type = type(dataset.nodes[1])
    dataset.nodes[50] = node_type(
        50,
        10.001,
        50.015,
        {"man_made": "mineshaft", "mineshaft_type": "air"},
    )
    dataset.relations[900].members.append(
        {"type": "node", "ref": 50, "role": "air_shaft"}
    )

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    shaft = next(event for event in model.events if event.osm_id == 50)
    assert shaft.kind == "air_shaft"
    assert shaft.match_method == "relation_node_projection"


def test_mouth_receiver_uses_waterway_relation_for_name_and_link(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    dataset.ways[300].tags.pop("name")
    relation_type = type(dataset.relations[900])
    dataset.relations[901] = relation_type(
        901,
        {
            "type": "waterway",
            "waterway": "river",
            "name": "Empfängerfluss",
            "wikidata": "QRECEIVER",
        },
        [{"type": "way", "ref": 300, "role": "main_stream"}],
    )

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.mouth_receiver is not None
    assert model.mouth_receiver.name == "Empfängerfluss"
    assert model.mouth_receiver.wikidata_id == "QRECEIVER"

    direct_output = tmp_path / "direct.svg"
    render_svg(model, direct_output)
    direct = direct_output.read_text(encoding="utf-8")
    assert 'data-wikidata-id="QRECEIVER"' in direct
    assert 'href="QRECEIVER.svg"' in direct
    assert 'data-osm-way-id="300"' in direct

    host_output = tmp_path / "host.svg"
    render_svg(
        model,
        host_output,
        embedded=True,
        waterway_link_mode="host",
    )
    host = host_output.read_text(encoding="utf-8")
    assert 'class="waterway-link waterway-link-host"' in host
    assert 'data-wikidata-id="QRECEIVER"' in host
    assert 'role="link" tabindex="0"' in host


def test_relation_side_stream_role_overrides_way_wikidata(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.02},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30],
                "tags": {
                    "waterway": "river",
                    "name": "Seitenlauf",
                    "wikidata": "QTEST",
                },
            },
        ]
    )
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"].append(
        {"type": "way", "ref": 500, "role": "side_stream"}
    )
    fixture = tmp_path / "wikidata-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)

    assert determine_main_way_ids(dataset, "QTEST") == {100}


def test_main_path_crosses_reservoir_flowline_and_pressurised_ways(tmp_path):
    elements = [
        {"type": "node", "id": node_id, "lon": 10.0, "lat": 50 + node_id / 100}
        for node_id in range(1, 7)
    ]
    elements.extend(
        [
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 101,
                "nodes": [3, 2],
                "tags": {"waterway": "flowline", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 102,
                "nodes": [4, 3],
                "tags": {
                    "waterway": "pressurised",
                    "man_made": "pipeline",
                    "name": "Testfluss",
                },
            },
            {
                "type": "way",
                "id": 103,
                "nodes": [5, 4],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 104,
                "nodes": [6, 5],
                "tags": {"waterway": "unbekannter_typ", "name": "Testfluss"},
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "wikidata": "QTEST",
                    "name": "Testfluss",
                },
                "members": [
                    {"type": "way", "ref": way_id, "role": "main_stream"}
                    for way_id in range(100, 105)
                ],
            },
        ]
    )
    fixture = tmp_path / "reservoir-main-connectors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.source_node_id == 5
    assert {101, 102}.issubset(result.main_way_ids)
    assert all(
        any(way_id in result.graph[a][b]["way_ids"] for a, b in result.main_edge_keys)
        for way_id in (101, 102)
    )
    findings = collect_osm_qa_findings(dataset, result, model)
    unsupported = [
        finding
        for finding in findings
        if finding.code == "unsupported_main_waterway_type"
    ]
    assert len(unsupported) == 1
    assert "OSM-Way 104" in unsupported[0].message
    assert "waterway=unbekannter_typ" in unsupported[0].message


def test_main_path_continues_from_flowline_into_underground_river_pipeline(tmp_path):
    """A Söse-style flowline/pipeline transition must not become the source."""
    elements = [
        {"type": "node", "id": node_id, "lon": 10.0, "lat": 50 + node_id / 100}
        for node_id in range(1, 5)
    ]
    elements.extend(
        [
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 101,
                "nodes": [3, 2],
                "tags": {"waterway": "flowline", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 102,
                "nodes": [4, 3],
                "tags": {
                    "waterway": "river",
                    "man_made": "pipeline",
                    "location": "underground",
                    "name": "Testfluss",
                },
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "wikidata": "QTEST",
                    "name": "Testfluss",
                },
                "members": [
                    {"type": "way", "ref": way_id, "role": "main_stream"}
                    for way_id in (100, 101, 102)
                ],
            },
        ]
    )
    fixture = tmp_path / "flowline-underground-river.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.source_node_id == 4
    assert {100, 101, 102} == result.main_way_ids
    assert len(model.main_path) == 4


def test_closed_water_area_at_source_is_rendered_as_source_waterbody(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Testteich",
                    "wikidata": "QWATER",
                },
            },
            {
                "type": "way",
                "id": 501,
                "nodes": [32, 3],
                "tags": {"waterway": "stream", "name": "Kein Quellgewässer"},
            },
            {"type": "node", "id": 32, "lon": 10.0, "lat": 50.03},
        ]
    )
    fixture = tmp_path / "source-waterbody.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is not None
    assert model.source_waterbody.object_type == "way"
    assert model.source_waterbody.osm_id == 500
    assert model.source_waterbody.name == "Testteich"
    assert model.source_waterbody.kind == "reservoir"
    assert model.source is not None
    assert model.source.kind == "source_area"
    assert model.source.object_type == "way"
    assert model.source.osm_id == 500
    assert model.source.name == "Testteich"
    assert model.source.subtype == "reservoir"
    assert model.source.wikidata_id == "QWATER"
    assert model.metadata["source_waterbody_candidates"] == [
        {
            "object_type": "way",
            "osm_id": 500,
            "name": "Testteich",
            "kind": "reservoir",
        }
    ]

    output = tmp_path / "source-waterbody.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="source-waterbody-way-500"' in svg
    assert 'data-osm-way-id="500"' in svg
    assert 'id="source-waterbody-label"' in svg
    assert "Testteich" in svg
    assert "Quellgewässer (Stausee)" in svg
    assert 'href="https://www.openstreetmap.org/way/500"' in svg
    assert '<path id="source-waterbody-shape"' in svg
    assert 'd="M 310 109.00 A 90 16 0 0 0 490 109.00"' in svg
    assert '<rect id="source-waterbody-shape"' not in svg
    assert 'id="main-stem" class="river main-stem" x1="400" y1="125.00"' in svg
    assert (
        'class="source-waterbody-shape receiver-area" '
        'd="M 60 626 A 27.5 7 0 0 0 115 626"' in svg
    )
    assert svg.index('id="source-waterbody-way-500"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-3"')

    geojson = river_geojson(model, dataset)
    source_feature = next(
        feature
        for feature in geojson["features"]
        if feature["id"] == "diagram-source-waterbody-way-500"
    )
    assert source_feature["properties"]["osm_way_ids"] == [500]
    assert source_feature["geometry"] == {
        "type": "Polygon",
        "coordinates": [
            [
                [10.0, 50.02],
                [9.99, 50.025],
                [10.01, 50.025],
                [10.0, 50.02],
            ]
        ],
    }

    data["elements"] = [
        element
        for element in data["elements"]
        if not (element["type"] == "way" and element["id"] == 500)
    ]
    linear_only_fixture = tmp_path / "linear-source-waterway.json"
    linear_only_fixture.write_text(json.dumps(data), encoding="utf-8")
    linear_only_dataset = load_dataset_file(linear_only_fixture)
    linear_only_model = build_river_model(
        linear_only_dataset,
        build_graph(linear_only_dataset, "QTEST"),
        "QTEST",
    )
    assert linear_only_model.source_waterbody is None


def test_source_bog_requires_boundary_contact_or_containment(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.019},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.019},
            {"type": "node", "id": 32, "lon": 10.01, "lat": 50.03},
            {"type": "node", "id": 33, "lon": 9.99, "lat": 50.03},
            {
                "type": "way",
                "id": 500,
                "nodes": [30, 31, 32, 33, 30],
                "tags": {
                    "natural": "wetland",
                    "wetland": "bog",
                    "name": "Quellmoor",
                },
            },
        ]
    )
    fixture = tmp_path / "source-bog.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source is not None
    assert model.source.kind == "source_area"
    assert model.source.subtype == "bog"
    assert model.source.name == "Quellmoor"

    # Move the mapped bog beside the endpoint. Mere proximity is not evidence
    # that the river originates there.
    for node_id in (30, 31, 32, 33):
        dataset.nodes[node_id].lon += 0.1
    nearby_model = build_river_model(
        dataset, build_graph(dataset, "QTEST"), "QTEST"
    )
    assert nearby_model.source_waterbody is None
    assert nearby_model.source is not None
    assert nearby_model.source.kind == "point"


def test_water_multipolygon_at_source_uses_relation_identity(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {"natural": "water", "name": "Rand-Way"},
            },
            {
                "type": "relation",
                "id": 950,
                "tags": {
                    "type": "multipolygon",
                    "natural": "water",
                    "water": "lake",
                    "name": "Relationssee",
                },
                "members": [{"type": "way", "ref": 500, "role": "outer"}],
            },
        ]
    )
    fixture = tmp_path / "source-water-relation.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is not None
    assert model.source_waterbody.object_type == "relation"
    assert model.source_waterbody.osm_id == 950
    assert model.source_waterbody.name == "Relationssee"
    assert model.metadata["source_waterbody_candidates"] == [
        {
            "object_type": "relation",
            "osm_id": 950,
            "name": "Relationssee",
            "kind": "lake",
        }
    ]

    geojson = river_geojson(model, dataset)
    source_feature = next(
        feature
        for feature in geojson["features"]
        if feature["id"] == "diagram-source-waterbody-relation-950"
    )
    assert source_feature["properties"]["osm_relation_ids"] == [950]
    assert source_feature["geometry"]["type"] == "Polygon"


def test_river_area_at_source_is_not_a_source_waterbody(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {
                    "natural": "water",
                    "water": "river",
                    "name": "Flussbett",
                },
            },
            {
                "type": "relation",
                "id": 950,
                "tags": {
                    "type": "multipolygon",
                    "natural": "water",
                    "water": "river",
                    "name": "Flussbett-Relation",
                },
                "members": [{"type": "way", "ref": 500, "role": "outer"}],
            },
            {
                "type": "way",
                "id": 501,
                "nodes": [3, 30, 31, 3],
                "tags": {
                    "waterway": "riverbank",
                    "name": "Altes Flussbett",
                },
            },
            {
                "type": "relation",
                "id": 951,
                "tags": {
                    "type": "multipolygon",
                    "waterway": "riverbank",
                    "name": "Alte Flussbett-Relation",
                },
                "members": [{"type": "way", "ref": 501, "role": "outer"}],
            },
        ]
    )
    fixture = tmp_path / "source-river-area.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is None
    assert model.metadata["source_waterbody_candidates"] == []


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


def test_dam_way_is_projected_event_and_not_a_waterway_branch(tmp_path):
    dataset = load_dataset_file(_linear_feature_fixture(tmp_path))
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert all(
        500 not in edge_data["way_ids"]
        for _a, _b, edge_data in result.graph.edges(data=True)
    )
    assert all(branch.way_id != 500 for branch in model.branches)
    dam = next(event for event in model.events if event.osm_id == 500)
    assert dam.node_id is None
    assert dam.object_type == "way"
    assert dam.kind == "dam"
    assert dam.label == "Vorstaumauer"
    assert dam.match_method == "shared_main_nodes"
    assert dam.matched_node_ids == [6, 3]
    assert dam.km == pytest.approx(sum(dam.matched_km_range) / 2)

    output = tmp_path / "dam.svg"
    render_svg(model, output, debug=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="event-way-500"' in svg
    assert 'id="event-symbol-way-500"' in svg
    assert 'id="debug-card-event-way-500"' in svg
    assert 'href="https://www.openstreetmap.org/way/500"' in svg
    assert "Trefferintervall:" in svg
    assert 'id="branch-way-500"' not in svg


def test_through_waterbody_is_a_passage_behind_main_stem(tmp_path):
    dataset = load_dataset_file(_linear_feature_fixture(tmp_path))
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    assert passage.object_type == "way"
    assert passage.kind == "reservoir"
    assert passage.label == "Vorsperre"
    assert passage.downstream_node_id == 2
    assert passage.upstream_node_id == 6
    assert passage.downstream_km < passage.upstream_km
    assert passage.matched_node_ids == [2, 6]

    output = tmp_path / "passage.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="passage-layer"' in svg
    assert 'id="passage-way-600"' in svg
    assert 'class="passage-shape passage-shape-reservoir"' in svg
    assert "Vorsperre" in svg
    assert 'id="debug-card-passage-way-600"' in svg
    assert 'href="https://www.openstreetmap.org/way/600"' in svg
    assert "Durchflossen: Stausee" in svg
    assert svg.index('id="branch-layer"') < svg.index('id="passage-way-600"')
    assert svg.index('id="passage-way-600"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-way-500"')


def test_containing_waterbody_and_boundary_dam_match_without_main_nodes(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.00},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 10.0, "lat": 50.02},
        {"type": "node", "id": 4, "lon": 10.0, "lat": 50.03},
        {"type": "node", "id": 10, "lon": 9.99, "lat": 50.005},
        {"type": "node", "id": 11, "lon": 10.01, "lat": 50.005},
        {"type": "node", "id": 12, "lon": 9.99, "lat": 50.025},
        {"type": "node", "id": 13, "lon": 10.01, "lat": 50.025},
        {
            "type": "way",
            "id": 100,
            "nodes": [4, 3, 2, 1],
            "tags": {"waterway": "river", "name": "Testfluss"},
        },
        {
            "type": "way",
            "id": 600,
            "nodes": [10, 12, 13, 11, 10],
            "tags": {
                "natural": "water",
                "water": "reservoir",
                "name": "Umschließender Stausee",
            },
        },
        {
            "type": "way",
            "id": 500,
            "nodes": [10, 11],
            "tags": {"waterway": "dam", "name": "Abschlussdamm"},
        },
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QTEST",
                "name": "Testfluss",
            },
            "members": [{"type": "way", "ref": 100, "role": "main_stream"}],
        },
    ]
    fixture = tmp_path / "containing-waterbody.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    assert passage.match_method == "contained_main_nodes"
    assert passage.matched_node_ids == [2, 3]
    assert passage.downstream_node_id == 2
    assert passage.upstream_node_id == 3

    dam = next(event for event in model.events if event.osm_id == 500)
    assert dam.kind == "dam"
    assert dam.match_method == "waterbody_boundary"
    assert dam.matched_node_ids == [10, 11]
    assert dam.km == passage.downstream_km
    assert dam.boundary_object_type == "way"
    assert dam.boundary_osm_id == 600


def test_reservoir_closing_dam_shares_its_downstream_boundary(tmp_path):
    data = json.loads(_linear_feature_fixture(tmp_path).read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 32, "lon": 9.99, "lat": 50.005},
            {"type": "node", "id": 33, "lon": 10.01, "lat": 50.005},
            {
                "type": "way",
                "id": 501,
                "nodes": [1, 32, 2, 33, 1],
                "tags": {"waterway": "dam", "name": "Abschlussdamm"},
            },
        ]
    )
    fixture = tmp_path / "reservoir-closing-dam.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    dam = next(event for event in model.events if event.osm_id == 501)
    assert passage.downstream_node_id == 2
    assert 2 in dam.matched_node_ids
    assert dam.km == passage.downstream_km
    assert dam.match_method == "passage_downstream_boundary"
    assert dam.boundary_object_type == "way"
    assert dam.boundary_osm_id == 600

    output = tmp_path / "reservoir-closing-dam.svg"
    render_svg(model, output, debug=True)
    svg = output.read_text(encoding="utf-8")
    assert "Unterer Rand des durchflossenen Gewässers" in svg
    assert 'href="https://www.openstreetmap.org/way/600"' in svg


def test_linear_rapids_are_a_passage_not_a_graph_edge(tmp_path):
    data = json.loads(_linear_feature_fixture(tmp_path).read_text(encoding="utf-8"))
    data["elements"] = [
        element
        for element in data["elements"]
        if not (element["type"] == "way" and element["id"] in {500, 600})
    ]
    data["elements"].append(
        {
            "type": "way",
            "id": 700,
            "nodes": [6, 2],
            "tags": {"waterway": "rapids", "name": "Wilde Strecke"},
        }
    )
    fixture = tmp_path / "rapids.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert all(
        700 not in edge_data["way_ids"]
        for _a, _b, edge_data in result.graph.edges(data=True)
    )
    assert all(branch.way_id != 700 for branch in model.branches)
    rapids = next(item for item in model.passages if item.osm_id == 700)
    assert rapids.kind == "rapids"
    assert rapids.label == "Wilde Strecke"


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


def test_named_headwaters_form_main_river_at_source(tmp_path):
    fixture = tmp_path / "source-formation.json"
    fixture.write_text(json.dumps(_source_formation_data()), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QOKER"), "QOKER")

    assert model.source_node_id == 2
    assert model.source_kind == "confluence"
    assert model.source_waterbody is None
    assert model.source is not None
    assert model.source.kind == "confluence"
    assert model.source.osm_id == 2
    assert {branch.name for branch in model.source_branches} == {
        "Kleine Oker",
        "Große Oker",
    }
    assert {branch.relation_id for branch in model.source_branches} == {901, 902}
    assert {branch.wikidata_id for branch in model.source_branches} == {
        "QSMALL",
        "QBIG",
    }
    assert not model.branches
    assert next(event for event in model.events if event.node_id == 2).kind == "formation"

    output = tmp_path / "source-formation.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="source-formation"' in svg
    assert 'id="source-branch-path-way-200"' in svg
    assert 'id="source-branch-path-way-300"' in svg
    assert 'data-osm-way-id="200" data-osm-relation-id="901"' in svg
    assert 'data-osm-way-id="300" data-osm-relation-id="902"' in svg
    assert 'flow-indicator-source-branch' in svg
    assert "Kleine Oker" in svg and "Große Oker" in svg
    assert 'class="event-symbol event-formation' in svg
    assert 'href="https://www.openstreetmap.org/relation/901"' in svg
    assert 'href="https://www.openstreetmap.org/relation/902"' in svg
    assert svg.index('id="source-formation"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-2"')


def test_main_river_continuation_prevents_false_source_formation(tmp_path):
    data = _source_formation_data(first_headwater_name="Oker")
    first_relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 901
    )
    first_relation["tags"]["wikidata"] = "QOKER"
    first_relation["members"][0]["role"] = "tributary"
    fixture = tmp_path / "source-continuation.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QOKER"), "QOKER")

    assert model.source_kind == "point"
    assert not model.source_branches
    assert next(event for event in model.events if event.node_id == 2).kind == "source"
    assert model.metadata["source_formation_rejected_reason"] == "target_continuation"

    messages = []
    output = tmp_path / "source-continuation.svg"
    process(
        "QOKER",
        dataset,
        tmp_path / "source-continuation-output.json",
        output,
        progress=messages.append,
        debug=True,
    )
    assert any(
        "keine Entstehung aus gleichrangigen Quellflüssen angenommen" in message
        for message in messages
    )
    assert "QA-Hinweis" not in output.read_text(encoding="utf-8")


def test_inflow_and_outflow_use_relation_name_when_direct_way_is_unnamed(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    tributary = next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 200
    )
    tributary["tags"].pop("name")
    data["elements"].extend(
        [
            {"type": "node", "id": 6, "lon": 10.01, "lat": 50.01},
            {
                "type": "way",
                "id": 400,
                "nodes": [2, 6],
                "tags": {"waterway": "canal"},
            },
            {
                "type": "relation",
                "id": 901,
                "tags": {
                    "type": "waterway",
                    "waterway": "stream",
                    "name": "Relationsbach",
                    "wikidata": "QRELATIONSBACH",
                },
                "members": [{"type": "way", "ref": 200, "role": ""}],
            },
            {
                "type": "relation",
                "id": 902,
                "tags": {
                    "type": "waterway",
                    "waterway": "canal",
                    "name": "Relationskanal",
                    "wikidata": "QRELATIONSKANAL",
                },
                "members": [{"type": "way", "ref": 400, "role": ""}],
            },
        ]
    )
    fixture = tmp_path / "relation-named-tributary.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    branch = next(branch for branch in model.branches if branch.way_id == 200)

    assert branch.label == "Relationsbach"
    assert branch.relation_id == 901
    assert branch.wikidata_id == "QRELATIONSBACH"
    assert branch.name_source == "relation"
    assert branch.qa_flags == ["name_from_relation_missing_way_name"]
    outflow = next(branch for branch in model.branches if branch.way_id == 400)
    assert outflow.kind == "distributary"
    assert outflow.label == "Relationskanal"
    assert outflow.relation_id == 902
    assert outflow.wikidata_id == "QRELATIONSKANAL"
    assert outflow.name_source == "relation"
    assert outflow.qa_flags == ["name_from_relation_missing_way_name"]

    output = tmp_path / "relation-named-tributary.svg"
    messages = []
    process(
        "QTEST",
        dataset,
        tmp_path / "relation-named-tributary.json",
        output,
        progress=messages.append,
        debug=True,
    )
    svg = output.read_text()
    assert "Relationsbach" in svg
    assert "Relationskanal" in svg
    assert 'href="https://www.openstreetmap.org/relation/901"' in svg
    assert 'href="https://www.openstreetmap.org/relation/902"' in svg
    assert 'href="QRELATIONSBACH.svg"' in svg
    assert 'href="QRELATIONSKANAL.svg"' in svg
    assert "QA-Hinweis" not in svg
    assert any(
        "QA-Hinweis: Zufluss 'Relationsbach': OSM-Way 200 ohne name=*; "
        "Name aus OSM-Relation 901" in message
        for message in messages
    )
    assert any(
        "QA-Hinweis: Abfluss 'Relationskanal': OSM-Way 400 ohne name=*; "
        "Name aus OSM-Relation 902" in message
        for message in messages
    )


def test_direct_way_name_takes_precedence_over_relation_name(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].append(
        {
            "type": "relation",
            "id": 901,
            "tags": {
                "type": "waterway",
                "waterway": "stream",
                "name": "Abweichender Relationsname",
            },
            "members": [{"type": "way", "ref": 200, "role": ""}],
        }
    )
    fixture = tmp_path / "way-and-relation-named-tributary.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    branch = next(branch for branch in model.branches if branch.way_id == 200)

    assert branch.label == "Testbach"
    assert branch.relation_id == 901
    assert branch.name_source == "way"
    assert not branch.qa_flags


def test_side_stream_has_two_main_connections():
    main_nodes = {1, 2, 3, 4}
    main_index = {1: 0, 2: 1, 3: 2, 4: 3}
    assert classify_branch([2, 10, 11, 4], main_nodes, main_index) == (
        "side_stream",
        2,
        4,
    )


def test_multiway_relation_is_one_side_stream():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert len(model.branches) == 1
    branch = model.branches[0]
    assert branch.kind == "side_stream"
    assert branch.label == "Mühlkanal"
    assert branch.way_ids == [201, 202, 203]
    assert branch.relation_id == 901
    assert branch.junction_node_id == 2
    assert branch.rejoin_node_id == 4
    assert branch.path_node_ids == [4, 11, 10, 2]
    assert branch.path_length_km > 1
    assert branch.connections == [
        {"node_id": 2, "km": branch.junction_km, "role": "inlet"},
        {"node_id": 4, "km": branch.rejoin_km, "role": "outlet"},
    ]
    assert not model.metadata["unresolved_side_stream_components"]
    dataset.merge_json(
        {
            "elements": [
                {"type": "node", "id": 20, "lon": 10.01, "lat": 50.001},
                {
                    "type": "way",
                    "id": 204,
                    "nodes": [20, 2],
                    "tags": {"waterway": "stream", "name": "Nur Zufluss"},
                },
                {
                    "type": "relation",
                    "id": 902,
                    "tags": {"type": "waterway", "waterway": "stream"},
                    "members": [{"type": "way", "ref": 204, "role": ""}],
                },
            ]
        }
    )
    assert side_stream_relation_ids(dataset, "QTEST") == [901]


def test_side_network_keeps_directed_inner_fork_and_its_features(tmp_path):
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    baseline = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    dataset.merge_json({"elements": [
        {"type": "node", "id": 12, "lon": 9.985, "lat": 50.002,
         "tags": {"waterway": "weir", "name": "Wehr am zweiten Lauf"}},
        {"type": "node", "id": 20, "lon": 9.980, "lat": 50.002},
        {"type": "node", "id": 23, "lon": 9.980, "lat": 50.003},
        {"type": "way", "id": 210, "nodes": [11, 12],
         "tags": {"waterway": "canal"}},
        {"type": "way", "id": 211, "nodes": [12, 10],
         "tags": {"waterway": "canal"}},
        {"type": "way", "id": 212, "nodes": [20, 12],
         "tags": {"waterway": "stream", "name": "Zulauf zweiter Lauf"}},
        {"type": "way", "id": 213, "nodes": [11, 23, 10],
         "tags": {"waterway": "stream", "name": "Anderer Wasserlauf"}},
        {"type": "relation", "id": 901,
         "tags": {"type": "waterway", "waterway": "canal", "name": "Mühlkanal"},
         "members": [{"type": "way", "ref": way_id, "role": ""}
                     for way_id in (201, 202, 203, 210, 211)]},
    ]})
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    assert model.main_length_km == pytest.approx(baseline.main_length_km)
    assert not model.metadata["unresolved_side_stream_components"]
    assert len(model.branches) == 1
    branch = model.branches[0]
    assert set(branch.way_ids) == {201, 202, 203, 210, 211}
    assert len(branch.side_paths) == 1
    assert branch.side_paths[0]["node_ids"] == [11, 12, 10], branch.path_node_ids
    assert branch.side_paths[0]["way_ids"] == [210, 211]
    assert 213 not in branch.way_ids
    assert [event.label for event in branch.side_events] == ["Wehr am zweiten Lauf"]
    assert [child.label for child in branch.side_tributaries] == ["Zulauf zweiter Lauf"]
    assert branch.side_events[0].side_route_index == 0
    assert branch.side_tributaries[0].side_route_index == 0
    restored = RiverModel.from_dict(model.as_dict())
    assert restored.branches[0].side_paths == branch.side_paths
    svg_path = tmp_path / "fork.svg"
    render_svg(restored, svg_path, embedded=True, debug=True)
    svg = svg_path.read_text(encoding="utf-8")
    root = ElementTree.fromstring(svg)
    route_element = next(element for element in root.iter()
                         if element.get("id") == "side-route-201-0")
    event_element = next(element for element in root.iter()
                         if element.get("id") == "event-symbol-node-12")
    assert route_element.get("d").startswith("M ")
    assert event_element is not None
    assert 'id="side-route-201-0"' in svg
    assert 'data-osm-way-ids="210,211"' in svg
    assert 'data-osm-way-id="210"' in svg
    assert 'id="event-node-12"' in svg
    assert 'id="branch-way-212"' in svg
    child_path = next(element for element in root.iter()
                      if element.get("id") == "branch-path-way-212")
    child_coordinates = [float(value) for value in child_path.get("d").split()
                         if value not in {"M", "L"}]
    assert abs(child_coordinates[0] - child_coordinates[2]) == 32
    diagram = next(feature for feature in river_geojson(restored, dataset)["features"]
                   if feature["id"] == "diagram-branch-way-201")
    assert {210, 211} <= set(diagram["properties"]["osm_way_ids"])
    route_feature = next(feature for feature in river_geojson(restored, dataset)["features"]
                         if feature["id"] == "diagram-side-route-201-0")
    assert route_feature["properties"]["osm_way_ids"] == [210, 211]


def _side_path_test_graph(routes):
    graph = nx.DiGraph()
    for way_id, nodes in enumerate(routes, start=1000):
        for first, second in zip(nodes, nodes[1:]):
            graph.add_edge(first, second, length_m=1, way_ids={way_id})
    return graph


@pytest.mark.parametrize(
    ("routes", "reason"),
    [
        ([[1, 3, 4, 2], [4, 3]], "cycle"),
        ([[1, *range(3, 84), 2]], "too_large"),
        ([[1, node, 2] for node in range(3, 21)], "path_limit"),
    ],
)
def test_side_network_reports_bounded_alternative_search(routes, reason):
    _paths, diagnostics = _directed_side_paths(
        _side_path_test_graph(routes),
        {1, 2},
    )

    assert [item["reason"] for item in diagnostics] == [reason]
    assert diagnostics[0]["way_ids"]


def test_side_network_diagnostics_become_qa_findings():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")
    model.metadata["unresolved_side_stream_components"] = [{
        "reason": "path_limit",
        "outlet_node_id": 4,
        "inlet_node_id": 2,
        "node_count": 18,
        "node_ids": [2, 4, 10, 11],
        "way_ids": [201, 202, 203],
        "limit": 16,
    }]

    findings = collect_osm_qa_findings(dataset, result, model)
    finding = next(item for item in findings if item.code == "side_network_path_limit")
    assert "mehr als 16 alternative Pfade" in finding.message
    assert finding.details["way_ids"] == [201, 202, 203]


def test_side_stream_tributary_and_events_are_not_main_stem_events(tmp_path):
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    dataset.merge_json({"elements": [
        {"type": "node", "id": 11, "lon": 9.990, "lat": 50.003,
         "tags": {"waterway": "weir", "name": "Seitenwehr"}},
        {"type": "node", "id": 20, "lon": 9.985, "lat": 50.001},
        {"type": "node", "id": 21, "lon": 9.980, "lat": 50.001},
        {"type": "node", "id": 22, "lon": 9.984, "lat": 50.002},
        {"type": "way", "id": 204, "nodes": [20, 10],
         "tags": {"waterway": "stream", "name": "Zulauf"}},
        {"type": "way", "id": 206, "nodes": [21, 20],
         "tags": {"waterway": "stream", "name": "Nebenbach des Zulaufs"}},
        {"type": "way", "id": 207, "nodes": [10, 22],
         "tags": {"waterway": "stream", "name": "Abfluss vom Seitenarm"}},
        {"type": "way", "id": 205, "nodes": [11, 10],
         "tags": {"waterway": "dam", "name": "Seitendamm"}},
    ]})
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    side = next(branch for branch in model.branches if branch.kind == "side_stream")
    assert [child.label for child in side.side_tributaries] == ["Zulauf"]
    assert side.side_tributaries[0].side_distance_km is not None
    assert {(event.kind, event.label) for event in side.side_events} == {
        ("weir", "Seitenwehr"), ("dam", "Seitendamm"),
    }
    assert all(event.node_id != 11 for event in model.events)

    restored = RiverModel.from_dict(model.as_dict())
    assert restored.branches[0].side_tributaries[0].label == "Zulauf"
    assert len(restored.branches[0].side_events) == 2
    svg_path = tmp_path / "side.svg"
    render_svg(restored, svg_path, embedded=True, debug=True)
    svg = svg_path.read_text(encoding="utf-8")
    assert 'id="branch-way-204"' in svg
    assert 'id="event-node-11"' in svg
    assert 'id="event-way-205"' in svg
    assert "Seitenarm ab Ausleitung" in svg
    features = river_geojson(restored, dataset)["features"]
    assert {"diagram-branch-way-204", "diagram-event-node-11",
            "diagram-event-way-205"} <= {feature["id"] for feature in features}


def test_single_way_side_stream_has_directed_connections():
    connections = directed_side_stream_connections(
        [30, 40, 20],
        {10, 20, 30},
        {20: 1_000, 30: 3_000},
    )
    assert connections == [
        {"node_id": 20, "km": 1.0, "role": "inlet"},
        {"node_id": 30, "km": 3.0, "role": "outlet"},
    ]


def test_reversed_connection_does_not_create_side_stream(tmp_path):
    data = {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.001},
            {"type": "node", "id": 3, "lon": 10.0, "lat": 50.002},
            {"type": "node", "id": 10, "lon": 9.99, "lat": 50.001},
            {
                "type": "way",
                "id": 100,
                "nodes": [3, 2, 1],
                "tags": {"waterway": "river", "wikidata": "QREV"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [10, 2],
                "tags": {"waterway": "river", "name": "Sieber-Test"},
            },
            {
                "type": "way",
                "id": 201,
                "nodes": [10, 3],
                "tags": {"waterway": "ditch", "name": "Gegenrichtung"},
            },
        ]
    }
    fixture = tmp_path / "reverse.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QREV"), "QREV")
    assert all(branch.kind != "side_stream" for branch in model.branches)
    assert {branch.kind for branch in model.branches} == {"tributary"}


def test_directed_side_network_groups_multiple_inlets(tmp_path):
    elements = [
        {"type": "node", "id": node, "lon": 10.0, "lat": 50 + node / 1000}
        for node in (1, 2, 3, 4, 5)
    ]
    elements.extend(
        [
            {"type": "node", "id": 10, "lon": 9.99, "lat": 50.005},
            {"type": "node", "id": 11, "lon": 9.99, "lat": 50.003},
            {
                "type": "way",
                "id": 100,
                "nodes": [5, 4, 3, 2, 1],
                "tags": {"waterway": "river", "wikidata": "QNET"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [5, 10, 11],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
            {
                "type": "way",
                "id": 201,
                "nodes": [11, 3],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
            {
                "type": "way",
                "id": 202,
                "nodes": [11, 2],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
        ]
    )
    fixture = tmp_path / "network.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QNET"), "QNET")
    side_streams = [branch for branch in model.branches if branch.kind == "side_stream"]
    assert len(side_streams) == 1
    assert [(item["node_id"], item["role"]) for item in side_streams[0].connections] == [
        (2, "inlet"),
        (3, "inlet"),
        (5, "outlet"),
    ]
