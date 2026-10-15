"""Exact mapped geometry, feature ordering, identities and serialized bytes."""
from types import SimpleNamespace as NS
import json
import random
import subprocess
import pytest
from riverfahrplan import geojson
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def prepared(case):
    d = OsmDataset()
    for ident, point in enumerate([(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)], 1):
        d.nodes[ident] = OsmNode(ident, *point)
    d.ways[10] = OsmWay(10, [3, 6, 4, 1], {})
    d.ways[11] = OsmWay(11, [1, 2, 5, 4, 1], {"natural": "water"})
    d.ways[12] = OsmWay(12, [3, 6], {})
    d.relations[20] = OsmRelation(20, {"type": "waterway", "wikidata": "Q1"}, [{"type": "way", "ref": 10}])
    def event(kind="node", ident=2, node=2):
        return NS(object_type=kind, osm_id=ident, node_id=node, kind="weir", label="Wehr 🦦")
    def branch(ident=10, relation=None):
        return NS(way_id=ident, way_ids=[ident], relation_id=relation, kind="side_stream",
                  label="Seite", side_paths=[], side_tributaries=[], side_events=[])
    m = NS(wikidata_id="Q1", name="Fluss Straße 🦦", main_path=[3, 2, 1], source_node_id=1,
           mouth_node_id=3, main_length_km=2.5, events=[event()], branches=[branch()],
           passages=[], source_branches=[], mouth_receiver=None, source_waterbody=None)
    if case == "polygon": m.events = [event("way", 11)]
    if case == "mixed":
        d.relations[21] = OsmRelation(21, {}, [{"type": "way", "ref": 11}, {"type": "way", "ref": 12}])
        m.branches[0].relation_id = 21
    if case == "multi": m.branches[0].way_ids = [12, 10, 12, 999]
    if case == "nested":
        d.relations[21] = OsmRelation(21, {}, [{"type": "way", "ref": 12}, {"type": "relation", "ref": 20}])
        d.relations[20].members = [{"type": "way", "ref": 10}, {"type": "relation", "ref": 21}, {"type": "way", "ref": 10}, {"type": "relation", "ref": 999}]
        m.branches[0].relation_id = 20
    if case == "missing_node": del d.nodes[6]
    if case == "missing_way": del d.ways[10]
    if case == "empty_way": d.ways[10].node_ids = []
    if case == "one_node": d.ways[10].node_ids = [1]
    if case == "line_area": d.ways[10].node_ids = [1, 2, 5, 4, 1]; d.ways[10].tags["area"] = "yes"
    if case == "area_yes": d.ways[11].tags = {"area": "yes"}; m.events = [event("way", 11)]
    if case == "empty_water": d.ways[11].tags = {"water": ""}; m.events = [event("way", 11)]
    if case == "null_water": d.ways[11].tags = {"water": None}; m.events = [event("way", 11)]
    if case == "event_fallback": m.events = [event(None, None, 2), event("", None, 1)]
    if case == "event_missing": m.events = [event("way", 999, 2), event(None, None, None)]
    if case == "duplicate_events": m.events *= 2
    if case == "side":
        m.branches[0].side_paths = [{"way_ids": [12, 10, 12]}]
        child = branch(12)
        child.side_events = [event("way", 11)]
        child.side_tributaries = [branch(11)]
        m.branches[0].side_tributaries = [child]
        m.branches[0].side_events = [event("way", 11), event()]
    if case == "objects":
        m.passages = [NS(object_type="way", osm_id=11, kind="lake", label="See")]
        m.mouth_receiver = NS(object_type="relation", osm_id=20, kind="river", name="Mündung")
        m.source_waterbody = NS(object_type="way", osm_id=11, kind="lake", name="Quelle")
        m.source_branches = [NS(way_id=12, way_ids=[12, 10], relation_id=None, waterway_type="stream", name="Quellfluss")]
    if case == "source_relation": m.source_branches = [NS(way_id=12, way_ids=[], relation_id=20, waterway_type="stream", name="Quellfluss")]
    if case == "fallback_relation": m.branches[0].relation_id = 999
    if case == "numeric_ref": d.relations[20].members[0]["ref"] = "١_٠"; m.branches[0].relation_id = 20
    if case == "identity_R": m.wikidata_id = "R20"
    if case == "identity_W": m.wikidata_id = "W10"
    if case == "identity_other": m.wikidata_id = "local"
    if case == "main_structure": d.relations[20].tags["waterway"] = "dam"
    if case == "empty_type": d.relations[20].tags = {"wikidata": "Q1", "waterway": ""}
    if case == "property_id": d.relations[20].osm_id = 21
    if case == "duplicate_property": d.relations[21] = OsmRelation(20, dict(d.relations[20].tags), [])
    if case == "signed_zero": d.nodes[1].lon = -0.0; d.nodes[2].lat = -0.0; m.main_length_km = -0.0
    return d, m


CASES = ["base", "polygon", "mixed", "multi", "nested", "missing_node", "missing_way", "empty_way", "one_node",
         "line_area", "area_yes", "empty_water", "null_water", "event_fallback", "event_missing", "duplicate_events",
         "side", "objects", "source_relation", "fallback_relation", "numeric_ref", "identity_R", "identity_W",
         "identity_other", "main_structure", "empty_type", "property_id", "duplicate_property", "signed_zero"]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_geojson_contract(case, backend, worker):
    dataset, model = prepared(case)
    expected = geojson.river_geojson(model, dataset)
    actual = geojson.river_geojson(model, dataset, backend=backend, rust_command=worker)
    assert actual == expected
    assert json.dumps(actual, ensure_ascii=False, separators=(",", ":")) == json.dumps(expected, ensure_ascii=False, separators=(",", ":"))


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_frozen_geojson(name, filename, identity, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths": del dataset.ways[13]
    model = build_river_model(dataset, build_graph(dataset, identity), identity)
    expected = geojson.river_geojson(model, dataset)
    actual = geojson.river_geojson(model, dataset, backend=backend, rust_command=worker)
    assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)


def test_float_roundtrip_and_coordinate_number_types(worker, tmp_path):
    dataset, model = prepared("base")
    rng = random.Random(47)
    for ident in range(100, 2148): dataset.nodes[ident] = OsmNode(ident, rng.uniform(-180, 180), rng.uniform(-90, 90))
    model.main_path = list(dataset.nodes)
    model.events = []; model.branches = []
    expected = geojson.write_river_geojson(model, dataset, tmp_path / "python.geojson")
    actual = geojson.write_river_geojson(model, dataset, tmp_path / "rust.geojson", backend="rust", rust_command=worker)
    assert actual.read_bytes() == expected.read_bytes()


def test_native_does_not_use_python_geometry_assembly(worker, monkeypatch):
    dataset, model = prepared("nested")
    expected = geojson.river_geojson(model, dataset)
    def forbidden(*args, **kwargs): raise AssertionError("Python GeoJSON assembly executed")
    for name in ["river_geojson_python", "_node_coordinates", "_way_geometry", "_ways_geometry", "_object_geometry", "_diagram_features", "relation_way_ids"]:
        monkeypatch.setattr(geojson, name, forbidden)
    assert geojson.river_geojson(model, dataset, backend="rust", rust_command=worker) == expected


@pytest.mark.parametrize("case", ["missing", "many_missing", "short"])
@pytest.mark.parametrize("backend", ["python", "rust"])
def test_rejects_incomplete_main_path(case, backend, worker):
    dataset, model = prepared("base")
    model.main_path = [999, 1] if case == "missing" else list(range(100, 112)) if case == "many_missing" else [1]
    with pytest.raises(ValueError, match="Koordinaten fehlen|mindestens zwei"):
        geojson.river_geojson(model, dataset, backend=backend, rust_command=worker)


@pytest.mark.parametrize("corruption", ["schema", "collection", "bbox", "main_id", "order", "coordinate", "kind", "identities", "geometry", "extra"])
def test_rejects_invalid_responses(corruption, monkeypatch):
    from riverfahrplan import river_geojson_rust
    dataset, model = prepared("base")
    response = {"schema_version": 1, "geojson": geojson.river_geojson(model, dataset)}
    data = response["geojson"]
    if corruption == "schema": response["schema_version"] = True
    if corruption == "collection": data["type"] = "Other"
    if corruption == "bbox": data["bbox"][0] = 99
    if corruption == "main_id": data["features"][0]["id"] = "river-unknown"
    if corruption == "order": data["features"][0]["geometry"]["coordinates"].reverse()
    if corruption == "coordinate": data["features"][1]["geometry"]["coordinates"] = [99, 99]
    if corruption == "kind": data["features"][1]["properties"]["diagram_object_type"] = "unknown"
    if corruption == "identities": data["features"][1]["properties"]["osm_node_ids"] = [True]
    if corruption == "geometry": data["features"][1]["geometry"]["type"] = "MultiPoint"
    if corruption == "extra": response["extra"] = True
    def fake(command, flag, payload, timeout, *, decoder): return decoder(response)
    monkeypatch.setattr(river_geojson_rust, "_run", fake)
    with pytest.raises(ValueError):
        geojson.river_geojson(model, dataset, backend="rust", rust_command="unused")


@pytest.mark.parametrize("corruption", ["schema", "node", "way", "relation", "extra", "coordinate", "length", "reference"])
def test_rejects_invalid_requests(corruption, worker, monkeypatch):
    from riverfahrplan import river_geojson_rust
    dataset, model = prepared("nested")
    payload = {}
    def capture(command, flag, request_data, timeout, *, decoder): payload.update(request_data); return {}
    monkeypatch.setattr(river_geojson_rust, "_run", capture)
    geojson.river_geojson(model, dataset, backend="rust", rust_command=worker)
    if corruption == "schema": payload["schema_version"] = 46
    if corruption == "node": payload["nodes"].append(payload["nodes"][0])
    if corruption == "way": payload["ways"].append(payload["ways"][0])
    if corruption == "relation": payload["relations"].append(payload["relations"][0])
    if corruption == "extra": payload["extra"] = True
    if corruption == "coordinate": payload["nodes"][0]["lon"] = "unknown"
    if corruption == "length": payload["model"]["main_length_km"] = None
    if corruption == "reference": payload["relations"][0]["members"][0]["reference"] = "invalid"
    result = subprocess.run([str(worker), "--river-geojson"], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0


def test_pipeline_native_outputs(worker, tmp_path):
    from riverfahrplan.pipeline import load_dataset_file, process
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    files = []
    for backend in ["python", "rust"]:
        target = tmp_path / (backend + ".geojson")
        process("QTEST", dataset, tmp_path / (backend + ".json"), tmp_path / (backend + ".svg"),
                geojson_path=target, geojson_backend=backend, qa_backend=backend,
                metadata_backend=backend, rust_command=worker)
        files.append(target.read_bytes())
    assert files[0] == files[1]


def test_explicit_backends():
    dataset, model = prepared("base")
    assert geojson.river_geojson(model, dataset, rust_command="missing")
    with pytest.raises(ValueError, match="backend"):
        geojson.river_geojson(model, dataset, backend="invalid")
