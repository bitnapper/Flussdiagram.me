import json
from pathlib import Path

from riverfahrplan.cache import JsonCache
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model, classify_branch
from riverfahrplan.overpass import DEFAULT_ENDPOINTS
from riverfahrplan.pipeline import load_dataset_file, process
from riverfahrplan.query_loader import QueryLoader


FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"


def test_query_template(tmp_path):
    (tmp_path / "q.overpass").write_text("{{WIKIDATA_ID}}", encoding="utf-8")
    assert QueryLoader(tmp_path).render("q.overpass", WIKIDATA_ID="Q445057") == "Q445057"


def test_cache_roundtrip(tmp_path):
    cache = JsonCache(tmp_path)
    data = {"elements": []}
    cache.save("Q1", "q", "abc", data)
    assert cache.load("Q1", "q", "abc") == data


def test_overpass_api_de_is_first_endpoint():
    assert DEFAULT_ENDPOINTS[0] == "https://overpass-api.de/api/interpreter"


def test_graph_and_model():
    dataset = load_dataset_file(FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.mouth_node_id == 1
    assert model.source_node_id == 3
    assert model.main_length_km > 2

    labels = " ".join(event.label for event in model.events)
    assert "Testwehr" in labels
    assert "Zufluss: Testbach" in labels
    assert "Abfluss: Testarm" in labels
    assert "Verzweigung" not in labels

    branches = {branch.label: branch for branch in model.branches}
    assert branches["Testbach"].kind == "tributary"
    assert branches["Testbach"].side == "left"
    assert branches["Testarm"].kind == "distributary"
    assert branches["Testarm"].side == "right"


def test_side_stream_has_two_main_connections():
    main_nodes = {1, 2, 3, 4}
    main_index = {1: 0, 2: 1, 3: 2, 4: 3}
    assert classify_branch([2, 10, 11, 4], main_nodes, main_index) == (
        "side_stream",
        2,
        4,
    )


def test_process_outputs(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    json_output = tmp_path / "river.json"
    svg_output = tmp_path / "river.svg"
    process("QTEST", dataset, json_output, svg_output)

    assert json.loads(json_output.read_text())["wikidata_id"] == "QTEST"
    svg = svg_output.read_text()
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in svg
    assert "Legende" in svg
    assert "Seite folgt der OSM-Geometrie" in svg
    assert "Testbach" in svg
    assert "Testarm" in svg


def test_load_dataset_file_reports_progress():
    messages = []
    dataset = load_dataset_file(FIXTURE, progress=messages.append)
    assert dataset.nodes
    assert any("OSM-Rohdaten:" in message for message in messages)
