"""Exact passage hit plans, holes, candidate suppression and polygon transition."""
from copy import deepcopy
import importlib.util
import json
import math
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from riverfahrplan import passage_nodes, passages
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


fixtures = module("passage_graph_fixtures", "test_graph_rust.py")
indexed = module("passage_indexed_fixtures", "test_passage_index_equivalence.py")
worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference


def synthetic():
    data = OsmDataset()
    path = list(range(1, 6))
    distances = {n: (n - 1) * 1000. for n in path}
    for ident, lon in zip(path, [-2., -1., 0., 1., 2.]):
        data.nodes[ident] = OsmNode(ident, lon, 0.)
    for ident, (lon, lat) in zip(range(10, 14), [(-.5, -1.), (1.5, -1.), (1.5, 1.), (-.5, 1.)]):
        data.nodes[ident] = OsmNode(ident, lon, lat)
    data.ways[100] = OsmWay(100, [10, 11, 12, 13, 10],
                            {"natural": "water", "water": "pond", "name": "Teich 🦖"})
    return data, path, distances


def relation(data, inner=False):
    data.relations[200] = OsmRelation(200, {"type": "multipolygon", "natural": "water", "name": "See"},
                                     [{"type": "way", "ref": 100, "role": "outer"}])
    if inner:
        for ident, (lon, lat) in zip(range(20, 24), [(-.25, -.5), (.25, -.5), (.25, .5), (-.25, .5)]):
            data.nodes[ident] = OsmNode(ident, lon, lat)
        data.ways[101] = OsmWay(101, [20, 21, 22, 23, 20], {})
        data.relations[200].members.append({"type": "way", "ref": 101, "role": "inner"})


@pytest.mark.parametrize("case", [
    "base", "boundary", "relation", "island", "inner_boundary", "open_rings", "missing_ring_node",
    "missing_way", "missing_path_node", "nested_relation", "unknown_role", "empty_role",
    "duplicate_member", "river_area", "stream_area", "stream_area_relation", "riverbank", "empty_water", "water_only", "unnamed",
    "empty_label", "rapids", "area_rapids", "no_hits", "one_hit", "zero_span", "distance_tie",
    "nonmonotonic_distances", "source_way", "source_relation", "big_ids", "repeated_path",
    "empty_path", "invalid_polygon", "missing_member_ref", "degenerate_ring", "same_id",
])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_passage_contract(case, backend, worker):
    data, path, distances = synthetic()
    source = None
    if case in {"relation", "island", "inner_boundary", "open_rings", "missing_way", "nested_relation",
                "unknown_role", "empty_role", "duplicate_member", "source_relation", "missing_member_ref", "same_id"}:
        relation(data, inner=case in {"island", "inner_boundary"})
    if case == "boundary": data.ways[100].node_ids = [2, 11, 12, 4, 2]
    if case == "inner_boundary": data.ways[101].node_ids = [3, 21, 22, 23, 3]
    if case == "open_rings":
        data.ways[100].node_ids = [10, 11, 12]
        data.ways[101] = OsmWay(101, [12, 13, 10], {})
        data.relations[200].members.append({"type": "way", "ref": 101, "role": "outer"})
    if case == "missing_ring_node": del data.nodes[10]
    if case == "missing_way": data.relations[200].members.append({"type": "way", "ref": 999, "role": "inner"})
    if case == "missing_path_node": del data.nodes[3]
    if case == "nested_relation": data.relations[200].members.append({"type": "relation", "ref": 900})
    if case == "unknown_role": data.relations[200].members[0]["role"] = "other"
    if case == "empty_role": data.relations[200].members[0]["role"] = ""
    if case == "duplicate_member": data.relations[200].members *= 2
    if case == "river_area": data.ways[100].tags["water"] = "river"
    if case == "stream_area": data.ways[100].tags["water"] = "stream"
    if case == "stream_area_relation":
        relation(data)
        data.relations[200].tags["water"] = "stream"
        data.ways[100].tags.clear()
    if case == "riverbank": data.ways[100].tags["waterway"] = "riverbank"
    if case == "empty_water": data.ways[100].tags = {"water": ""}
    if case == "water_only": data.ways[100].tags = {"water": "lake"}
    if case == "unnamed": del data.ways[100].tags["name"]
    if case == "empty_label": data.ways[100].tags["name"] = ""
    if case == "rapids": data.ways[100] = OsmWay(100, [2, 3, 4, 3], {"waterway": "rapids"})
    if case == "area_rapids": data.ways[100].tags["waterway"] = "rapids"
    if case in {"no_hits", "one_hit"}:
        for ident in range(10, 14): data.nodes[ident].lon += 10 if case == "no_hits" else .75
    if case == "zero_span": distances = {n: 0. for n in path}
    if case == "distance_tie": distances[3] = distances[2]; distances[4] = distances[5]
    if case == "nonmonotonic_distances": distances = {n: 5000. - distances[n] for n in path}
    if case == "source_way": source = SimpleNamespace(object_type="way", osm_id=100)
    if case == "source_relation": source = SimpleNamespace(object_type="relation", osm_id=200)
    if case == "big_ids":
        data.ways[2**60] = data.ways.pop(100); data.ways[2**60].osm_id = 2**60
    if case == "repeated_path": path = [3, 1, 2, 3, 4, 5, 1]
    if case == "empty_path": path, distances = [], {}
    if case == "invalid_polygon": data.ways[100].node_ids = [10, 12, 11, 13, 10]
    if case == "missing_member_ref": data.relations[200].members.append({"type": "way", "role": "other"})
    if case == "degenerate_ring": data.ways[100].node_ids = [10, 10, 10, 10]
    if case == "same_id": data.relations[100] = data.relations.pop(200); data.relations[100].osm_id = 100
    before = data.to_overpass_json()
    expected = passages.find_passages_python(data, path, distances, source)
    actual = passages.find_passages(data, path, distances, source, backend=backend, rust_command=worker)
    assert actual == expected
    if case in {"stream_area", "stream_area_relation"}:
        assert not actual
    assert data.to_overpass_json() == before


@pytest.mark.parametrize("seed", [0, 17, 92])
@pytest.mark.parametrize("prepared", [False, True])
def test_complete_indexed_geometry_and_side_route_candidates(seed, prepared, worker):
    data, path, distances = indexed.dataset_case(seed)
    index = passages.WaterAreaCandidates(data)
    for route in [path, path[40:80], path[:3], path[-3:]]:
        candidates = index.for_path(route) if prepared else None
        expected = passages.find_passages_python(data, route, distances, None, candidates=candidates)
        actual = passages.find_passages(data, route, distances, None, candidates=candidates,
                                         backend="compare", rust_command=worker)
        assert actual == expected


def test_100_varied_area_layouts(worker):
    for seed in range(100):
        data, path, distances = indexed.dataset_case(seed)
        passages.find_passages(data, path, distances, None, backend="compare", rust_command=worker)


@pytest.mark.parametrize("offset", [-math.inf, 0., math.inf])
def test_boundary_adjacent_coordinates(offset, worker):
    data, path, distances = synthetic()
    x = -.5 if offset == 0 else math.nextafter(-.5, offset)
    data.nodes[3].lon = x
    expected = passages.find_passages_python(data, path, distances, None)
    actual = passages.find_passages(data, path, distances, None, backend="compare", rust_command=worker)
    assert actual == expected


def test_native_hits_do_not_use_python_hit_or_containment_algorithms(worker, monkeypatch):
    data, path, distances = synthetic()
    expected = passages.find_passages_python(data, path, distances, None)
    def forbidden(*args, **kwargs): raise AssertionError("Python passage algorithm used")
    for name in ["find_passages_python", "_water_area_main_hits", "_main_hits", "_point_in_closed_way",
                 "_closed_way_bounds", "_passage_from_hits", "_passage_from_polygon"]:
        monkeypatch.setattr(passages, name, forbidden)
    assert passages.find_passages(data, path, distances, None, backend="rust", rust_command=worker) == expected


def test_polygon_overlay_remains_an_explicit_transition(worker, monkeypatch):
    data, path, distances = synthetic()
    data.nodes[10].lon = data.nodes[13].lon = .1
    data.nodes[11].lon = data.nodes[12].lon = .2
    expected = passages.find_passages_python(data, path, distances, None)
    assert expected[0].match_method == "polygon_intersection"
    original = passages._passage_from_polygon
    calls = []
    def counted(*args, **kwargs): calls.append(args[4]); return original(*args, **kwargs)
    monkeypatch.setattr(passages, "_passage_from_polygon", counted)
    assert passages.find_passages(data, path, distances, None, backend="rust", rust_command=worker) == expected
    assert calls == [100]


def test_missing_source_polygon_still_executes_transition(worker, monkeypatch):
    data, path, distances = synthetic()
    data.nodes[10].lon = data.nodes[13].lon = .1
    data.nodes[11].lon = data.nodes[12].lon = .2
    def failed(*args, **kwargs): raise ValueError("polygon error")
    monkeypatch.setattr(passages, "_passage_from_polygon", failed)
    with pytest.raises(ValueError, match="polygon error"):
        passages.find_passages(data, path, distances, SimpleNamespace(object_type="way", osm_id=100),
                               backend="rust", rust_command=worker)


@pytest.mark.parametrize("change", ["schema", "unknown", "duplicate_node", "duplicate_way", "duplicate_relation",
                                   "path_distance", "unknown_candidate", "duplicate_candidate", "nonfinite"])
def test_native_rejects_invalid_requests(change, worker, monkeypatch):
    data, path, distances = synthetic()
    relation(data)
    captured = []
    def fake(command, mode, request, timeout, **kwargs): captured.append(deepcopy(request)); return []
    monkeypatch.setattr(passage_nodes, "_run", fake)
    passage_nodes.find_passages(data, path, distances, None, backend="rust", rust_command=worker)
    payload = captured[0]
    if change == "schema": payload["schema_version"] = 1
    if change == "unknown": payload["unknown"] = 0
    if change == "duplicate_node": payload["nodes"].append(payload["nodes"][0])
    if change == "duplicate_way": payload["ways"].append(payload["ways"][0])
    if change == "duplicate_relation": payload["relations"].append(payload["relations"][0])
    if change == "path_distance": payload["path"].append({"id": 1, "distance_m": 99.})
    if change == "unknown_candidate": payload["way_ids"].append(999)
    if change == "duplicate_candidate": payload["way_ids"].append(100)
    if change == "nonfinite": payload["nodes"][0]["lon"] = float("inf")
    actual = subprocess.run([worker, "--passage-nodes"], input=json.dumps(payload), text=True, capture_output=True)
    assert actual.returncode != 0 and not actual.stdout


@pytest.mark.parametrize("change", ["schema", "unknown", "identity", "boolean_id", "missing", "duplicate",
                                   "polygon", "range", "hit_order", "duplicate_hit", "label", "kind",
                                   "boundary", "method", "nonfinite", "extra_passage_field"])
def test_adapter_rejects_corrupted_plans(change, worker, monkeypatch):
    data, path, distances = synthetic()
    request = None
    def capture(command, mode, payload, timeout, **kwargs):
        nonlocal request
        request = payload
        return []
    monkeypatch.setattr(passage_nodes, "_run", capture)
    passage_nodes.find_passages(data, path, distances, None, backend="rust", rust_command=worker)
    raw = subprocess.run([worker, "--passage-nodes"], input=json.dumps(request), text=True, capture_output=True, check=True)
    payload = json.loads(raw.stdout)
    plan = payload["plans"][0]
    p = plan["passage"]
    if change == "schema": payload["schema_version"] = True
    if change == "unknown": payload["extra"] = 0
    if change == "identity": plan["osm_id"] = 999
    if change == "boolean_id": plan["osm_id"] = True
    if change == "missing": payload["plans"] = []
    if change == "duplicate": payload["plans"] *= 2
    if change == "polygon": plan["needs_polygon"] = True
    if change == "range": p["upstream_km"] += 1.
    if change == "hit_order": p["matched_node_ids"].reverse()
    if change == "duplicate_hit": p["matched_node_ids"].append(p["matched_node_ids"][0])
    if change == "label": p["label"] = "wrong"
    if change == "kind": p["kind"] = "rapids"
    if change == "boundary": p["downstream_node_id"] = True
    if change == "method": p["match_method"] = "polygon_intersection"
    if change == "nonfinite": p["downstream_km"] = float("nan")
    if change == "extra_passage_field": p["extra"] = 1
    def corrupt(command, mode, request, timeout, *, decoder): return decoder(payload)
    monkeypatch.setattr(passage_nodes, "_run", corrupt)
    with pytest.raises(ValueError):
        passage_nodes.find_passages(data, path, distances, None, backend="rust", rust_command=worker)


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
def test_full_model_parity(name, filename, river_id, old, worker):
    data = reference.load_case(filename, old)
    if name == "equal_paths": del data.ways[13]
    baseline = json.loads((fixtures.ROOT / "tests/fixtures/graph_reference.json").read_text())
    for backend in ["rust", "compare"]:
        actual = reference.snapshot(data, river_id, passages_backend=backend, rust_command=worker)
        assert reference.differences(baseline["cases"][name]["output"], actual) == []


def test_python_default_and_explicit_backend_errors():
    data, path, distances = synthetic()
    assert passages.find_passages(data, path, distances, None) == passages.find_passages_python(data, path, distances, None)
    for backend in ["unknown", "rust", "compare"]:
        with pytest.raises(ValueError): passages.find_passages(data, path, distances, None, backend=backend)


def test_compare_rejects_plausible_but_wrong_containment_result(monkeypatch):
    from dataclasses import asdict
    data, path, distances = synthetic()
    p = asdict(passages.find_passages_python(data, path, distances, None)[0])
    p.update(matched_node_ids=[2, 4], downstream_node_id=2, downstream_km=1.)
    payload = {"schema_version": 1, "plans": [
        {"object_type": "way", "osm_id": 100, "passage": p, "needs_polygon": False}]}
    def corrupt(command, mode, request, timeout, *, decoder): return decoder(payload)
    monkeypatch.setattr(passage_nodes, "_run", corrupt)
    before = data.to_overpass_json()
    with pytest.raises(ValueError, match="mismatch"):
        passages.find_passages(data, path, distances, None, backend="compare", rust_command="mock")
    assert data.to_overpass_json() == before


def test_juessee_side_route_uses_native_candidate_stage(worker, monkeypatch):
    data = reference.load_case("muehlengraben_terminal_and_lake.json")
    graph = fixtures.build_graph(data, "Q89992007")
    expected = fixtures.build_river_model(data, graph, "Q89992007")
    calls = []
    original = passage_nodes._run
    def counted(command, mode, request, timeout, **kwargs):
        calls.append(deepcopy(request))
        return original(command, mode, request, timeout, **kwargs)
    monkeypatch.setattr(passage_nodes, "_run", counted)
    actual = fixtures.build_river_model(data, graph, "Q89992007", passages_backend="rust", rust_command=worker)
    assert actual.as_dict() == expected.as_dict()
    assert len(calls) > 1
    assert any(72168 in p["relation_ids"] and {4815218, 30670529} <= set(p["member_way_ids"])
               for p in calls[1:])
    lake = [e for branch in actual.branches for e in branch.side_events if e.kind == "waterbody"]
    assert len(lake) == 1 and lake[0].osm_id == 72168


def test_stream_area_is_ignored_in_retained_model(worker):
    from riverfahrplan.native_model import build_native_river_model

    data, path, _ = synthetic()
    data.ways[1] = OsmWay(1, list(reversed(path)), {"waterway": "river", "wikidata": "QTEST"})
    control = build_native_river_model(data, "QTEST", rust_command=worker)
    assert any(p.osm_id == 100 for p in control.passages)
    data.ways[100].tags["water"] = "stream"
    actual = build_native_river_model(data, "QTEST", rust_command=worker)
    assert not actual.passages

    data = reference.load_case("muehlengraben_terminal_and_lake.json")
    control = build_native_river_model(data, "Q89992007", rust_command=worker)
    assert any(e.kind == "waterbody" and e.osm_id == 72168
               for branch in control.branches for e in branch.side_events)
    data.relations[72168].tags["water"] = "stream"
    actual = build_native_river_model(data, "Q89992007", rust_command=worker)
    assert all(e.kind != "waterbody" or e.osm_id != 72168
               for branch in actual.branches for e in branch.side_events)


@pytest.mark.parametrize("mode", ["contained", "island", "split_ring", "between_vertices"])
def test_actual_pbf_passage_geometry(mode, worker, osmium, tmp_path):
    data, path, _ = synthetic()
    if mode in {"island", "split_ring"}: relation(data, inner=mode == "island")
    if mode == "split_ring":
        data.ways[100].node_ids = [10, 11, 12]
        data.ways[101] = OsmWay(101, [12, 13, 10], {})
        data.relations[200].members.append({"type": "way", "ref": 101, "role": "outer"})
    if mode == "between_vertices":
        data.nodes[10].lon = data.nodes[13].lon = .1
        data.nodes[11].lon = data.nodes[12].lon = .2
    data.ways[1] = OsmWay(1, list(reversed(path)), {"waterway": "river", "wikidata": "QTEST"})
    pbf = fixtures.pbf_fixtures.make_pbf(data.to_overpass_json(), tmp_path / "areas.pbf", osmium)
    from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
    loaded = load_pbf_dataset(pbf, osmium_command=osmium, expressions=REGIONAL_FILTER_EXPRESSIONS)
    graph = fixtures.build_graph(loaded, "QTEST")
    expected = fixtures.build_river_model(loaded, graph, "QTEST")
    assert expected.passages
    for backend in ["rust", "compare"]:
        actual = fixtures.build_river_model(loaded, graph, "QTEST", passages_backend=backend, rust_command=worker)
        assert actual.as_dict() == expected.as_dict()
