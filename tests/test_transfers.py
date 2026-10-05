import json
import xml.etree.ElementTree as ET

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.pipeline import (
    load_dataset_file,
    side_stream_relation_ids,
    transfer_hint_relation_ids,
)
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.regional import RegionalDatasetIndex
from riverfahrplan.resources import default_query_dir
from riverfahrplan.svg_renderer import render_svg


def _transfer_data():
    return {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.010},
            {"type": "node", "id": 3, "lon": 10.0, "lat": 50.020},
            {"type": "node", "id": 10, "lon": 10.010, "lat": 50.010},
            {"type": "node", "id": 20, "lon": 10.020, "lat": 50.010},
            {"type": "node", "id": 30, "lon": 10.020, "lat": 50.000},
            {
                "type": "way", "id": 100, "nodes": [3, 2, 1],
                "tags": {
                    "waterway": "river", "name": "Quellfluss",
                    "wikidata": "QSOURCE",
                },
            },
            {
                "type": "way", "id": 200, "nodes": [2, 10, 20],
                "tags": {"waterway": "canal", "name": "Überleitungsgraben"},
            },
            {
                "type": "way", "id": 300, "nodes": [20, 30],
                "tags": {
                    "waterway": "river", "name": "Zielbach",
                    "wikidata": "QTARGET",
                },
            },
            {
                "type": "relation", "id": 900,
                "tags": {
                    "type": "waterway", "waterway": "river",
                    "name": "Quellfluss", "wikidata": "QSOURCE",
                },
                "members": [
                    {"type": "way", "ref": 100, "role": "main_stream"}
                ],
            },
            {
                "type": "relation", "id": 901,
                "tags": {
                    "type": "waterway", "waterway": "river",
                    "name": "Zielbach", "wikidata": "QTARGET",
                },
                "members": [
                    {"type": "way", "ref": 300, "role": "main_stream"}
                ],
            },
            {
                "type": "relation", "id": 902,
                "tags": {
                    "type": "waterway", "waterway": "canal",
                    "name": "Überleitungsgraben", "destination": "Zielbach",
                },
                "members": [
                    {"type": "way", "ref": 200, "role": "main_stream"}
                ],
            },
        ]
    }


def _dataset(tmp_path):
    path = tmp_path / "transfer.json"
    path.write_text(json.dumps(_transfer_data()), encoding="utf-8")
    return load_dataset_file(path)


def test_transfer_is_one_non_recursive_branch_on_source_river(tmp_path):
    dataset = _dataset(tmp_path)
    model = build_river_model(dataset, build_graph(dataset, "QSOURCE"), "QSOURCE")

    transfers = [branch for branch in model.branches if branch.kind == "transfer"]
    assert len(transfers) == 1
    branch = transfers[0]
    assert branch.label == "Überleitungsgraben"
    assert branch.relation_id == 902
    assert branch.way_ids == [200]
    assert branch.transfer_role == "source"
    assert branch.connections == [{
        "node_id": 2, "km": branch.junction_km, "role": "outlet",
    }]
    assert branch.transfer_connections == [{
        "node_id": 20,
        "object_type": "relation",
        "osm_id": 901,
        "name": "Zielbach",
        "wikidata_id": "QTARGET",
        "waterway_type": "river",
        "role": "destination",
    }]
    assert all(item.kind != "distributary" for item in model.branches)
    assert all(not item.side_tributaries for item in transfers)

    restored = type(model).from_dict(model.as_dict())
    assert restored.branches[0].transfer_connections == branch.transfer_connections

    svg_path = tmp_path / "source.svg"
    render_svg(model, svg_path, debug=True, legend=True)
    svg = svg_path.read_text(encoding="utf-8")
    label = ET.fromstring(svg).find(".//*[@id='branch-label-way-200']")
    label_text = "".join(label.itertext())
    assert "Überleitungsgraben" in label_text
    assert "Zielbach" not in label_text
    assert "→" not in label_text
    assert 'class="branch branch-transfer"' in svg
    assert "flow-indicator-transfer" in svg
    assert "Zielgewässer: Zielbach" in svg


def test_same_transfer_is_incoming_on_destination_river(tmp_path):
    dataset = _dataset(tmp_path)
    model = build_river_model(dataset, build_graph(dataset, "QTARGET"), "QTARGET")

    branch = next(branch for branch in model.branches if branch.kind == "transfer")
    assert branch.transfer_role == "destination"
    assert branch.transfer_connections[0]["name"] == "Quellfluss"
    assert branch.connections[0]["role"] == "inlet"

    svg_path = tmp_path / "target.svg"
    render_svg(model, svg_path)
    root = ET.parse(svg_path).getroot()
    assert model.source_donor.connection_kind == 'continuation'
    assert root.find(".//*[@id='branch-label-way-200']") is None
    label = root.find(".//*[@id='source-donor-label']")
    label_text = "".join(label.itertext())
    assert "Überleitungsgraben" in label_text
    assert "Quellfluss" not in label_text
    assert "→" not in label_text


def test_way_direction_is_authoritative_for_transfer_role(tmp_path):
    data = _transfer_data()
    transfer = next(item for item in data["elements"] if item.get("id") == 200)
    transfer["nodes"] = list(reversed(transfer["nodes"]))
    path = tmp_path / "reversed.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(path)

    source_model = build_river_model(
        dataset, build_graph(dataset, "QSOURCE"), "QSOURCE"
    )
    target_model = build_river_model(
        dataset, build_graph(dataset, "QTARGET"), "QTARGET"
    )
    assert next(
        branch for branch in source_model.branches if branch.kind == "transfer"
    ).transfer_role == "destination"
    assert next(
        branch for branch in target_model.branches if branch.kind == "transfer"
    ).transfer_role == "source"


def test_destination_tag_without_connected_other_river_is_not_a_transfer(tmp_path):
    data = _transfer_data()
    data["elements"] = [
        item for item in data["elements"] if item.get("id") not in {300, 901}
    ]
    path = tmp_path / "distributary.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(path)

    model = build_river_model(dataset, build_graph(dataset, "QSOURCE"), "QSOURCE")
    assert all(branch.kind != "transfer" for branch in model.branches)
    assert next(branch for branch in model.branches if branch.way_id == 200).kind == (
        "distributary"
    )


def test_overpass_and_regional_acquisition_include_transfer_opposite(tmp_path):
    dataset = _dataset(tmp_path)
    assert side_stream_relation_ids(dataset, "QSOURCE") == [902]
    assert side_stream_relation_ids(dataset, "QTARGET") == [902]
    assert transfer_hint_relation_ids(dataset, [902]) == [902]

    query = QueryLoader(default_query_dir()).render(
        "side_stream_relations.overpass",
        RELATION_IDS="902",
        TRANSFER_RELATION_IDS="902",
    )
    assert "way(bn.transfer_nodes)" in query
    assert "rel(bw.transfer_neighbors)" in query

    for qid, opposite_way_id in (("QSOURCE", 300), ("QTARGET", 100)):
        subset = RegionalDatasetIndex(dataset).subset_for(qid)
        assert 200 in subset.ways
        assert opposite_way_id in subset.ways
        assert 902 in subset.relations
        model = build_river_model(subset, build_graph(subset, qid), qid)
        assert [branch.kind for branch in model.branches].count("transfer") == 1
