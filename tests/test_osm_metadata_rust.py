"""Native public-object selection preserves Python roles and opaque tags."""
from types import SimpleNamespace as NS
import json
import subprocess

import pytest

from riverfahrplan import metadata
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def example(identity="Q1"):
    dataset = OsmDataset()
    for ident in range(1, 8):
        dataset.nodes[ident] = OsmNode(ident, 10., 50., {"z": "Straße 🦦", "a": {"opaque": [1, None]}})
    for ident in range(10, 15):
        dataset.ways[ident] = OsmWay(ident, [], {"name": "", "number": 3})
    dataset.relations[20] = OsmRelation(20, {"wikidata": "Q1"}, [])
    dataset.relations[21] = OsmRelation(21, {}, [])
    def event(kind, ident, node=None, boundary=None):
        return NS(object_type=kind, osm_id=ident, node_id=node,
                  boundary_object_type="relation", boundary_osm_id=boundary)
    side = event("way", 12, 7, 21)
    branch = NS(way_id=11, way_ids=[11, 12, 999], relation_id=21,
                junction_node_id=3, side_events=[side, side], side_tributaries=[NS(way_id=14)])
    model = NS(wikidata_id=identity, mouth_node_id=1, source_node_id=2,
               events=[event("way", 10, 3, 20), event(None, None, 4), event("unknown", 5)],
               branches=[branch], passages=[event("node", 5)],
               mouth_receiver=event("way", 12), source_waterbody=event("relation", 21),
               source_donor=event("node", 6),
               source_branches=[NS(way_id=13, way_ids=[12, 13], relation_id=21)])
    return dataset, model


@pytest.mark.parametrize("identity", ["Q1", "R20", "missing", ""])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_roles_order_and_original_tags(identity, backend, worker):
    dataset, model = example(identity)
    expected = metadata.collect_osm_metadata(dataset, model, [10, 10, 999])
    actual = metadata.collect_osm_metadata(dataset, model, [10, 10, 999], backend=backend, rust_command=worker)
    assert actual == expected
    assert not any(o["osm_id"] in {7, 14} for o in actual)
    node = next(o for o in actual if o["object_type"] == "node")
    assert list(node["tags"]) == ["z", "a"]
    assert node["tags"]["a"] is dataset.nodes[node["osm_id"]].tags["a"]


def test_native_does_not_call_python_collector(worker, monkeypatch):
    dataset, model = example()
    expected = metadata.collect_osm_metadata(dataset, model, [10])
    def forbidden(*args, **kwargs):
        raise AssertionError("Python metadata selection executed")
    monkeypatch.setattr(metadata, "collect_osm_metadata_python", forbidden)
    monkeypatch.setattr(metadata, "_object", forbidden)
    assert metadata.collect_osm_metadata(dataset, model, [10], backend="rust", rust_command=worker) == expected


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_frozen_model_metadata(name, filename, identity, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths":
        del dataset.ways[13]
    result = build_graph(dataset, identity)
    model = build_river_model(dataset, result, identity)
    expected = metadata.collect_osm_metadata(dataset, model, result.main_way_ids)
    assert metadata.collect_osm_metadata(dataset, model, result.main_way_ids,
                                       backend=backend, rust_command=worker) == expected


def test_dictionary_keys_and_relation_properties(worker):
    dataset, model = example("R99")
    dataset.relations[20].osm_id = 99
    assert metadata.collect_osm_metadata(dataset, model, [10], backend="compare", rust_command=worker) == metadata.collect_osm_metadata(dataset, model, [10])


def test_default_ignores_worker_and_unknown_backend_rejected():
    dataset, model = example()
    assert metadata.collect_osm_metadata(dataset, model, [], rust_command="missing")
    with pytest.raises(ValueError, match="backend"):
        metadata.collect_osm_metadata(dataset, model, [], backend="invalid")


@pytest.mark.parametrize("corruption", ["schema", "unknown_id", "duplicate", "order", "role", "empty_roles", "extra"])
def test_invalid_worker_responses(corruption, monkeypatch):
    from riverfahrplan import osm_metadata_rust
    dataset, model = example()
    response = {"schema_version": 1, "objects": [
        {"object_type": "node", "osm_id": 1, "roles": ["main"]},
        {"object_type": "node", "osm_id": 2, "roles": ["main"]}]}
    if corruption == "schema": response["schema_version"] = True
    if corruption == "unknown_id": response["objects"][0]["osm_id"] = 999
    if corruption == "duplicate": response["objects"][1] = response["objects"][0]
    if corruption == "order": response["objects"].reverse()
    if corruption == "role": response["objects"][0]["roles"] = ["invented"]
    if corruption == "empty_roles": response["objects"][0]["roles"] = []
    if corruption == "extra": response["extra"] = 1
    def fake_run(command, flag, payload, timeout, *, decoder):
        return decoder(response)
    monkeypatch.setattr(osm_metadata_rust, "_run", fake_run)
    with pytest.raises(ValueError):
        metadata.collect_osm_metadata(dataset, model, [], backend="rust", rust_command="unused")


@pytest.mark.parametrize("corruption", ["schema", "duplicate", "unknown_collection", "extra"])
def test_invalid_worker_requests(corruption, worker, monkeypatch):
    from riverfahrplan import osm_metadata_rust
    dataset, model = example()
    captured = {}
    def capture(command, flag, payload, timeout, *, decoder):
        captured.update(payload)
        return []
    monkeypatch.setattr(osm_metadata_rust, "_run", capture)
    metadata.collect_osm_metadata(dataset, model, [], backend="rust", rust_command=worker)
    if corruption == "schema": captured["schema_version"] = 42
    if corruption == "duplicate": captured["known_objects"]["node"].append(1)
    if corruption == "unknown_collection": captured["known_objects"]["other"] = []
    if corruption == "extra": captured["extra"] = 1
    result = subprocess.run([str(worker), "--osm-metadata"], input=json.dumps(captured),
                            text=True, capture_output=True)
    assert result.returncode != 0
