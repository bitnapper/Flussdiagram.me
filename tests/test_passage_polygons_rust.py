"""Native GEOS assembly/overlay parity, runtime ownership and complete models."""
from copy import deepcopy
from dataclasses import asdict
import json
import math
from pathlib import Path
import subprocess
import sys

import pytest

from riverfahrplan import areas, passage_polygons, passages
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation

from test_passage_nodes_rust import fixtures, indexed, module

worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference
node_fixtures = module("polygon_node_fixtures", "test_passage_nodes_rust.py")


def case_data(case):
    data = OsmDataset()
    path = [1, 2, 3]
    for ident, lon in [(1, -2.), (2, 0.), (3, 2.)]:
        data.nodes[ident] = OsmNode(ident, lon, 0.)
    distances = {1: 0., 2: 2000., 3: 4000.}

    def ring(ident, left, right, bottom, top):
        ids = [ident * 10 + i for i in range(4)]
        for n, (lon, lat) in zip(ids, [(left, bottom), (right, bottom), (right, top), (left, top)]):
            data.nodes[n] = OsmNode(n, lon, lat)
        data.ways[ident] = OsmWay(ident, ids + ids[:1], {})
        return ident

    ring(100, -1., 1., -1., 1.)
    data.ways[100].tags = {"natural": "water", "water": "pond", "name": "Teich 🦖🐈"}
    object_type, obj = "way", data.ways[100]
    relation_cases = {"relation", "hole", "inner_boundary", "split_outer", "split_inner", "multi_outer",
                      "overlap_outer", "duplicate_outer", "duplicate_inner", "missing_member", "nested_member",
                      "unknown_role", "empty_role", "inner_only", "incomplete_inner", "empty_inner", "invalid_relation"}
    if case in relation_cases:
        data.relations[200] = OsmRelation(200, dict(obj.tags), [{"type": "way", "ref": 100, "role": "outer"}])
        object_type, obj = "relation", data.relations[200]
    if case in {"hole", "inner_boundary", "split_inner", "duplicate_inner", "incomplete_inner", "empty_inner"}:
        ring(101, -.25, .25, -.5, .5)
        obj.members.append({"type": "way", "ref": 101, "role": "inner"})
    if case == "between_vertices": path = [1, 3]
    if case == "boundary":
        for n in path: data.nodes[n].lat = 1.
    if case == "touch": path = [1, 3]; data.nodes[3].lon = 0.; data.nodes[3].lat = 2.
    if case == "inner_boundary": data.nodes[2].lon = -.25
    if case in {"split_outer", "split_inner"}:
        ident = 100 if case == "split_outer" else 101
        ids = data.ways[ident].node_ids
        data.ways[ident].node_ids = ids[:3]
        data.ways[102] = OsmWay(102, ids[2:], {})
        obj.members.append({"type": "way", "ref": 102, "role": "outer" if ident == 100 else "inner"})
    if case in {"multi_outer", "overlap_outer"}:
        ring(101, 3. if case == "multi_outer" else .5, 4., -1., 1.)
        obj.members.append({"type": "way", "ref": 101, "role": "outer"})
        data.nodes[3].lon = 6.
    if case == "duplicate_outer": obj.members *= 2
    if case == "duplicate_inner": obj.members.append(dict(obj.members[-1]))
    if case == "missing_member": obj.members.append({"type": "way", "ref": 999, "role": "inner"})
    if case == "nested_member": obj.members.append({"type": "relation", "ref": 999, "role": "outer"})
    if case == "unknown_role": obj.members[0]["role"] = "other"
    if case == "empty_role": obj.members[0]["role"] = ""
    if case == "inner_only": obj.members[0]["role"] = "inner"
    if case == "incomplete_inner": del data.nodes[data.ways[101].node_ids[0]]
    if case == "empty_inner": data.ways[101].node_ids = data.ways[101].node_ids[:2]
    if case in {"invalid_way", "invalid_relation"}:
        ids = data.ways[100].node_ids
        data.ways[100].node_ids = [ids[0], ids[2], ids[1], ids[3], ids[0]]
    if case == "degenerate":
        for n in data.ways[100].node_ids: data.nodes[n].lat = 0.
    if case == "missing_node": del data.nodes[data.ways[100].node_ids[0]]
    if case == "rapids_area": obj.tags["waterway"] = "rapids"
    if case == "unnamed": obj.tags.pop("name")
    if case == "empty_label": obj.tags["name"] = ""
    if case == "zero_span": distances = {n: 0. for n in path}
    if case == "repeated_path": path = [1, 2, 1, 3, 2]
    if case == "reversed_path": path.reverse()
    if case == "negative_km": distances = {n: d - 5000 for n, d in distances.items()}
    if case == "zero_segment": data.nodes[1].lon = data.nodes[2].lon; path = [1, 2]
    if case == "large_ids": data.ways[2**60] = data.ways.pop(100); obj.osm_id = 2**60
    if case == "nearly_boundary": data.nodes[2].lon = math.nextafter(1., math.inf)
    if case == "multi_crossing": path = [1, 3, 2, 1]
    return data, path, distances, object_type, obj


CASES = ["square", "between_vertices", "boundary", "touch", "relation", "hole", "inner_boundary",
         "split_outer", "split_inner", "multi_outer", "overlap_outer", "duplicate_outer", "duplicate_inner",
         "missing_member", "nested_member", "unknown_role", "empty_role", "inner_only", "incomplete_inner",
         "empty_inner", "invalid_way", "invalid_relation", "degenerate", "missing_node", "rapids_area",
         "unnamed", "empty_label", "zero_span", "repeated_path", "reversed_path", "negative_km",
         "zero_segment", "large_ids", "nearly_boundary", "multi_crossing"]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_exact_polygon_component(case, backend, worker):
    data, path, distances, object_type, obj = case_data(case)
    before = data.to_overpass_json()
    expected = passage_polygons.polygon_passage(data, path, distances, object_type, obj)
    actual = passage_polygons.polygon_passage(data, path, distances, object_type, obj,
                                               backend=backend, rust_command=worker)
    assert actual == expected
    assert data.to_overpass_json() == before
    if case == "hole": assert actual.matched_node_ids == []
    if case == "zero_span": assert actual is not None and actual.downstream_km == actual.upstream_km == 0.


@pytest.mark.parametrize("case", ["split_outer", "hole", "between_vertices"])
def test_native_polygon_execution_without_python_geometry(case, worker, monkeypatch):
    data, path, distances, object_type, obj = case_data(case)
    expected = passage_polygons.polygon_passage(data, path, distances, object_type, obj)
    assert expected is not None
    def forbidden(*args, **kwargs): raise AssertionError("Python polygon execution")
    for name in ["_relation_polygon", "_passage_from_polygon", "Polygon", "LineString", "Point"]:
        monkeypatch.setattr(passages, name, forbidden)
    monkeypatch.setattr(areas, "_rings", forbidden)
    actual = passage_polygons.polygon_passage(data, path, distances, object_type, obj,
                                               backend="rust", rust_command=worker)
    assert actual == expected


def test_entire_passage_detection_can_use_native_geometry(worker, monkeypatch):
    data, path, distances, _, _ = case_data("split_outer")
    expected = passages.find_passages(data, path, distances, None)
    def forbidden(*args, **kwargs): raise AssertionError("Python passage geometry execution")
    for name in ["_relation_polygon", "_passage_from_polygon", "_water_area_main_hits", "_point_in_closed_way",
                 "_passage_from_hits", "Polygon", "LineString", "Point"]:
        monkeypatch.setattr(passages, name, forbidden)
    actual = passages.find_passages(data, path, distances, None, backend="rust",
                                   polygons_backend="rust", rust_command=worker)
    assert actual == expected


def test_100_varied_native_polygon_layouts(worker):
    for seed in range(100):
        data, path, distances = indexed.dataset_case(seed)
        passages.find_passages(data, path, distances, None, backend="rust",
                               polygons_backend="compare", rust_command=worker)


def test_python_does_not_resolve_native_runtime(monkeypatch):
    data, path, distances, object_type, obj = case_data("square")
    def forbidden(*args): raise AssertionError("native runtime lookup")
    monkeypatch.setattr(passage_polygons, "geos_runtime", forbidden)
    assert passage_polygons.polygon_passage(data, path, distances, object_type, obj) is not None


@pytest.mark.skipif(sys.platform != "linux", reason="ELF bundled-runtime regression")
def test_bundled_core_without_origin_search_path(tmp_path, worker, monkeypatch):
    library, version = passage_polygons.geos_runtime()
    original = Path(library)
    cores = list(original.parent.glob("libgeos-*.so*"))
    if len(cores) != 1:
        pytest.skip("requires a bundled GEOS core")
    # Keep SONAME/DT_NEEDED intact; disable RPATH if present. Older wheels
    # already lack $ORIGIN, which is the original CI regression.
    binary = original.read_bytes()
    assert binary.startswith(b"\x7fELF")
    copied = tmp_path / original.name
    copied.write_bytes(binary.replace(b"$ORIGIN", b"/absent"))
    (tmp_path / cores[0].name).write_bytes(cores[0].read_bytes())
    monkeypatch.setattr(passage_polygons, "geos_runtime", lambda ignored: (str(copied), version))
    data, path, distances, object_type, obj = case_data("square")
    passage_polygons.polygon_passage(data, path, distances, object_type, obj,
                                    backend="compare", rust_command=worker)
    # Missing the core still fails; no system/runtime fallback is allowed.
    (tmp_path / cores[0].name).unlink()
    with pytest.raises(ValueError, match="GEOS load failed"):
        passage_polygons.polygon_passage(data, path, distances, object_type, obj,
                                        backend="rust", rust_command=worker)


@pytest.mark.parametrize("failure", ["missing_library", "wrong_version"])
def test_runtime_failures_are_strict(failure, worker, monkeypatch):
    data, path, distances, object_type, obj = case_data("square")
    library, version = passage_polygons.geos_runtime()
    if failure == "missing_library": library = "/nonexistent/geos-runtime.so"
    else: version = "0.0.0-CAPI-0.0.0"
    monkeypatch.setattr(passage_polygons, "geos_runtime", lambda ignored: (library, version))
    def forbidden(*args, **kwargs): raise AssertionError("hidden Python fallback")
    monkeypatch.setattr(passages, "_passage_from_polygon", forbidden)
    with pytest.raises(ValueError):
        passage_polygons.polygon_passage(data, path, distances, object_type, obj,
                                         backend="rust", rust_command=worker)


def capture_request(monkeypatch):
    data, path, distances, object_type, obj = case_data("relation")
    captured = []
    def capture(command, mode, request, timeout, **kwargs): captured.append(deepcopy(request)); return None
    monkeypatch.setattr(passage_polygons, "_run", capture)
    passage_polygons.polygon_passage(data, path, distances, object_type, obj, backend="rust", rust_command="unused")
    return captured[0]


@pytest.mark.parametrize("change", ["version", "unknown", "duplicate_node", "duplicate_way", "nonfinite",
                                   "inconsistent_path", "target_type", "target_nodes", "missing_ref", "boolean_id"])
def test_native_protocol_errors(change, worker, monkeypatch):
    request = capture_request(monkeypatch)
    if change == "version": request["schema_version"] = 1
    if change == "unknown": request["unknown"] = 0
    if change == "duplicate_node": request["nodes"].append(request["nodes"][0])
    if change == "duplicate_way": request["ways"].append(request["ways"][0])
    if change == "nonfinite": request["nodes"][0]["lon"] = float("nan")
    if change == "inconsistent_path": request["path"].append({"id": 1, "distance_m": 9.})
    if change == "target_type": request["target"]["object_type"] = "node"
    if change == "target_nodes": request["target"]["node_ids"] = [1]
    if change == "missing_ref": request["target"]["members"][0]["reference"] = None
    if change == "boolean_id": request["target"]["osm_id"] = True
    result = subprocess.run([worker, "--polygon-passages"], input=json.dumps(request), text=True, capture_output=True)
    assert result.returncode != 0 and not result.stdout


@pytest.mark.parametrize("change", ["schema", "runtime", "identity", "boolean_id", "range", "nonfinite", "kind",
                                   "label", "method", "node", "duplicate_hits", "unknown_field"])
def test_response_validation(change, monkeypatch):
    data, path, distances, object_type, obj = case_data("square")
    version = passage_polygons.geos_runtime()[1]
    p = asdict(passage_polygons.polygon_passage(data, path, distances, object_type, obj))
    response = {"schema_version": 1, "geos_version": version, "passage": p}
    if change == "schema": response["schema_version"] = True
    if change == "runtime": response["geos_version"] = "wrong"
    if change == "identity": p["osm_id"] = 999
    if change == "boolean_id": p["osm_id"] = True
    if change == "range": p["downstream_km"] = p["upstream_km"] + 1
    if change == "nonfinite": p["downstream_km"] = float("inf")
    if change == "kind": p["kind"] = "dam"
    if change == "label": p["label"] = "wrong"
    if change == "method": p["match_method"] = "shared_main_nodes"
    if change == "node": p["downstream_node_id"] = 999
    if change == "duplicate_hits": p["matched_node_ids"] *= 2
    if change == "unknown_field": p["extra"] = 1
    def corrupt(command, mode, request, timeout, *, decoder): return decoder(response)
    monkeypatch.setattr(passage_polygons, "_run", corrupt)
    with pytest.raises(ValueError):
        passage_polygons.polygon_passage(data, path, distances, object_type, obj, backend="rust", rust_command="mock")


def test_compare_detects_semantically_wrong_valid_response(monkeypatch):
    data, path, distances, object_type, obj = case_data("square")
    version = passage_polygons.geos_runtime()[1]
    p = asdict(passage_polygons.polygon_passage(data, path, distances, object_type, obj))
    p["downstream_km"] += .01
    def corrupt(command, mode, request, timeout, *, decoder):
        return decoder({"schema_version": 1, "geos_version": version, "passage": p})
    monkeypatch.setattr(passage_polygons, "_run", corrupt)
    with pytest.raises(ValueError, match="mismatch"):
        passage_polygons.polygon_passage(data, path, distances, object_type, obj, backend="compare", rust_command="mock")


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
@pytest.mark.parametrize("nodes,polygons", [("python", "rust"), ("rust", "rust"), ("compare", "compare")])
def test_complete_model(name, filename, river_id, old, nodes, polygons, worker):
    data = reference.load_case(filename, old)
    if name == "equal_paths": del data.ways[13]
    frozen = json.loads((fixtures.ROOT / "tests/fixtures/graph_reference.json").read_text())
    actual = reference.snapshot(data, river_id, passages_backend=nodes, polygons_backend=polygons, rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"], actual) == []


@pytest.mark.parametrize("mode", ["contained", "island", "split_ring", "between_vertices"])
def test_real_pbf_native_polygons(mode, worker, osmium, tmp_path):
    data, path, _ = node_fixtures.synthetic()
    if mode in {"island", "split_ring"}: node_fixtures.relation(data, inner=mode == "island")
    if mode == "split_ring":
        data.ways[100].node_ids = [10, 11, 12]
        data.ways[101] = OsmWay(101, [12, 13, 10], {})
        data.relations[200].members.append({"type": "way", "ref": 101, "role": "outer"})
    if mode == "between_vertices":
        data.nodes[10].lon = data.nodes[13].lon = .1
        data.nodes[11].lon = data.nodes[12].lon = .2
    data.ways[1] = OsmWay(1, list(reversed(path)), {"waterway": "river", "wikidata": "QTEST"})
    pbf = fixtures.pbf_fixtures.make_pbf(data.to_overpass_json(), tmp_path / "polygons.pbf", osmium)
    from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
    loaded = load_pbf_dataset(pbf, osmium_command=osmium, expressions=REGIONAL_FILTER_EXPRESSIONS)
    graph = fixtures.build_graph(loaded, "QTEST")
    expected = fixtures.build_river_model(loaded, graph, "QTEST")
    assert expected.passages
    for backend in ["rust", "compare"]:
        actual = fixtures.build_river_model(loaded, graph, "QTEST", passages_backend=backend,
                                            polygons_backend=backend, rust_command=worker)
        assert actual.as_dict() == expected.as_dict()
