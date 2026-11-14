"""Terminal area parity: different completeness/contact rules, ordered identities."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys
from types import SimpleNamespace

import pytest

from riverfahrplan import sources, terminal_waterbodies
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference


def ring(data, ident, left=-1., right=1., bottom=-1., top=1., tags=None):
    ids = [ident * 10 + i for i in range(4)]
    for n, (x, y) in zip(ids, [(left,bottom), (right,bottom), (right,top), (left,top)]):
        data.nodes[n] = OsmNode(n, x, y)
    data.ways[ident] = OsmWay(ident, ids + ids[:1], tags or {})


CASES = ["base", "outside", "boundary", "near_boundary", "beyond_tolerance", "vertex", "reversed",
         "degenerate", "self_crossing", "open_way", "short_way", "missing_node", "missing_node_contact",
         "main_way", "relation", "hole", "inner_boundary", "inner_contact", "split_outer", "split_reversed",
         "split_inner", "open_outer", "open_inner", "missing_way", "missing_inner", "duplicate_member",
         "missing_ref", "nested_relation", "unknown_role", "unknown_role_contact", "empty_role", "null_role",
         "wetland", "wetland_subtype", "water_only", "empty_water", "river", "stream", "canal", "riverbank", "linear",
         "coastline", "unnamed", "empty_name", "empty_wikidata", "prefer_name", "prefer_wikidata",
         "prefer_relation", "numeric_tie", "same_id", "large_id", "distinct_coordinate_ids", "extreme_finite"]


def case_data(case):
    d = OsmDataset()
    d.nodes[1] = OsmNode(1, 0., 0.)
    ring(d, 100, tags={"natural":"water", "water":"pond", "name":"Quellsee 🦖🐈", "wikidata":"QLAKE"})
    main = set()
    relation_cases = {"relation", "hole", "inner_boundary", "inner_contact", "split_outer", "split_reversed",
                      "split_inner", "open_outer", "open_inner", "missing_way", "missing_inner", "duplicate_member",
                      "missing_ref", "nested_relation", "unknown_role", "unknown_role_contact", "empty_role", "null_role", "same_id"}
    if case in relation_cases:
        d.relations[200] = OsmRelation(200, dict(d.ways[100].tags, type="multipolygon"),
                                      [{"type":"way", "ref":100, "role":"outer"}])
    if case in {"hole", "inner_boundary", "inner_contact", "split_inner", "open_inner", "missing_inner"}:
        ring(d, 101, -.25, .25, -.5, .5)
        d.relations[200].members.append({"type":"way", "ref":101, "role":"inner"})
    if case == "outside": d.nodes[1].lon = 2.
    if case == "boundary": d.nodes[1].lon = -1.
    if case == "near_boundary": d.nodes[1].lon = -1. - 2e-13
    if case == "beyond_tolerance": d.nodes[1].lon = -1. - 2e-12
    if case == "vertex": d.nodes[1].lon = d.nodes[1].lat = -1.
    if case == "reversed": d.ways[100].node_ids.reverse()
    if case == "degenerate":
        for n in d.ways[100].node_ids: d.nodes[n].lat = 0.
    if case == "self_crossing": d.ways[100].node_ids = [1000,1002,1001,1003,1000]
    if case == "open_way": d.ways[100].node_ids.pop()
    if case == "short_way": d.ways[100].node_ids = [1000,1001,1000]
    if case in {"missing_node", "missing_node_contact"}: del d.nodes[1001]
    if case == "missing_node_contact": d.ways[100].node_ids[0] = d.ways[100].node_ids[-1] = 1
    if case == "main_way": main.add(100)
    if case == "inner_boundary": d.nodes[1].lon = -.25
    if case == "inner_contact": d.ways[101].node_ids[0] = d.ways[101].node_ids[-1] = 1
    if case in {"split_outer", "split_reversed", "split_inner"}:
        ident = 101 if case == "split_inner" else 100
        ids = d.ways[ident].node_ids
        d.ways[ident].node_ids = ids[:3]
        d.ways[102] = OsmWay(102, ids[2:][::-1] if case == "split_reversed" else ids[2:], {})
        d.relations[200].members.append({"type":"way", "ref":102, "role":"inner" if ident == 101 else "outer"})
    if case in {"open_outer", "open_inner"}: d.ways[101 if case == "open_inner" else 100].node_ids.pop()
    if case == "missing_way": d.relations[200].members.append({"type":"way", "ref":999, "role":"outer"})
    if case == "missing_inner": del d.nodes[1010]
    if case == "duplicate_member": d.relations[200].members *= 2
    if case == "missing_ref": d.relations[200].members.append({"type":"way", "role":"inner"})
    if case == "nested_relation": d.relations[200].members.append({"type":"relation", "ref":999, "role":"outer"})
    if case in {"unknown_role", "unknown_role_contact"}: d.relations[200].members[0]["role"] = "other"
    if case == "unknown_role_contact": d.ways[100].node_ids[0] = d.ways[100].node_ids[-1] = 1
    if case == "empty_role": d.relations[200].members[0]["role"] = ""
    if case == "null_role": d.relations[200].members[0]["role"] = None
    if case in {"wetland", "wetland_subtype"}:
        d.ways[100].tags = {"natural":"wetland", "name":"Moor"}
        if case == "wetland_subtype": d.ways[100].tags["wetland"] = "bog"
    if case == "water_only": d.ways[100].tags = {"water":"lake"}
    if case == "empty_water": d.ways[100].tags = {"water":""}
    if case in {"river", "stream", "canal"}: d.ways[100].tags["water"] = case
    if case == "riverbank": d.ways[100].tags["waterway"] = "riverbank"
    if case == "linear": d.ways[100].tags["waterway"] = "stream"
    if case == "coastline": d.ways[100].tags["natural"] = "coastline"
    if case == "unnamed": d.ways[100].tags.pop("name")
    if case == "empty_name": d.ways[100].tags["name"] = ""
    if case == "empty_wikidata": d.ways[100].tags["wikidata"] = ""
    if case in {"prefer_name", "prefer_wikidata", "numeric_tie", "prefer_relation"}:
        ring(d, 99, tags={"natural":"water", "water":"lake", "name":"Zweiter See"})
        if case == "prefer_name": d.ways[100].tags["name"] = ""
        if case == "prefer_wikidata": d.ways[99].tags["wikidata"] = ""
        if case == "prefer_relation":
            d.relations[200] = OsmRelation(200, {"type":"multipolygon","natural":"water"},
                                          [{"type":"way","ref":100}])
    if case == "same_id":
        r = d.relations.pop(200); r.osm_id = 100; d.relations[100] = r
    if case == "large_id":
        w = d.ways.pop(100); w.osm_id = 2**60; d.ways[w.osm_id] = w
    if case == "distinct_coordinate_ids":
        d.nodes[1999] = deepcopy(d.nodes[1000]); d.nodes[1999].osm_id = 1999
        d.ways[100].node_ids[-1] = 1999
    if case == "extreme_finite":
        d.nodes[1].lon, d.nodes[1].lat = 1e308, -1e308
        d.nodes[1000].lon = d.nodes[1000].lat = -1e308
        d.nodes[1001].lon = d.nodes[1001].lat = 1e308
        d.ways[100].node_ids = [1000,1001,1000,1000]
    return d, main


def select(d, main, mode, backend="python", command=None):
    if mode == "mouth": return sources.find_mouth_waterbody(d, 1, backend=backend, rust_command=command)
    return sources.find_source_waterbody(d, SimpleNamespace(main_way_ids=main), [1], backend=backend, rust_command=command)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("mode", ["source", "mouth"])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_exact_terminal_selection(case, mode, backend, worker):
    d, main = case_data(case)
    before = deepcopy(d.to_overpass_json())
    actual = select(d, main, mode, backend, worker)
    assert actual == select(d, main, mode)
    if case == "stream":
        assert actual == ((None, []) if mode == "source" else None)
    assert d.to_overpass_json() == before


@pytest.mark.parametrize("case", ["split_reversed", "inner_contact", "missing_node_contact", "unknown_role_contact"])
@pytest.mark.parametrize("mode", ["source", "mouth"])
def test_native_execution_without_python_geometry(case, mode, worker, monkeypatch):
    d, main = case_data(case)
    expected = select(d, main, mode)
    def forbidden(*args, **kwargs): raise AssertionError("Python terminal geometry executed")
    for name in ["_point_in_ring", "_point_on_segment", "_closed_rings", "_relation_contains_node",
                 "find_source_waterbody_python", "find_mouth_waterbody_python"]:
        monkeypatch.setattr(sources, name, forbidden)
    assert select(d, main, mode, "rust", worker) == expected


def test_source_and_mouth_have_intentionally_different_rules(worker):
    for case in ["inner_contact", "missing_inner", "missing_way", "missing_ref", "wetland", "main_way", "linear"]:
        d, main = case_data(case)
        source = select(d, main, "source", "compare", worker)[0]
        mouth = select(d, main, "mouth", "compare", worker)
        assert source != mouth, case


def test_100_varied_layouts_and_object_orders(worker):
    rng = random.Random(19019)
    for _ in range(100):
        d, main = case_data("base")
        for ident in range(110, 115):
            x, y = rng.uniform(-2,2), rng.uniform(-2,2)
            ring(d, ident, x-.5, x+.5, y-.5, y+.5,
                 {"natural":"wetland" if ident%2 else "water", "name":"" if ident%3 else "Moor"})
        items = list(d.ways.items()); rng.shuffle(items); d.ways = dict(items)
        for mode in ["source", "mouth"]: select(d, main, mode, "compare", worker)


def capture_request(monkeypatch):
    captured = []
    def capture(command, mode, request, timeout, **kwargs): captured.append(deepcopy(request)); return None
    monkeypatch.setattr(terminal_waterbodies, "_run", capture)
    d, main = case_data("relation")
    select(d, main, "source", "rust", "unused")
    return captured[0]


@pytest.mark.parametrize("change", ["schema", "mode", "unknown", "duplicate_node", "duplicate_way", "duplicate_relation",
                                    "missing_terminal", "bad_main_order", "duplicate_main", "bad_coordinate", "bad_member"])
def test_native_request_rejection(change, worker, monkeypatch):
    req = capture_request(monkeypatch)
    if change == "schema": req["schema_version"] = 0
    if change == "mode": req["mode"] = "nearest"
    if change == "unknown": req["extra"] = 1
    if change == "duplicate_node": req["nodes"].append(req["nodes"][0])
    if change == "duplicate_way": req["ways"].append(req["ways"][0])
    if change == "duplicate_relation": req["relations"].append(req["relations"][0])
    if change == "missing_terminal": req["node_id"] = 999
    if change == "bad_main_order": req["main_way_ids"] = [2,1]
    if change == "duplicate_main": req["main_way_ids"] = [1,1]
    if change == "bad_coordinate": req["nodes"][0]["lat"] = "nan"
    if change == "bad_member": req["relations"][0]["members"][0]["reference"] = True
    result = subprocess.run([worker, "--terminal-waterbodies"], input=json.dumps(req), text=True, capture_output=True)
    assert result.returncode != 0
    assert not result.stdout


@pytest.mark.parametrize("change", ["schema", "boolean_schema", "extra", "not_list", "identity", "boolean_id", "unknown_type",
                                    "name", "kind", "wikidata", "bank", "duplicate", "order", "field"])
def test_strict_response_validation(change, monkeypatch):
    d, main = case_data("numeric_tie")
    expected = select(d, main, "source")[1]
    fields = {"object_type", "osm_id", "name", "kind", "bank", "wikidata_id"}
    response = {"schema_version":1, "candidates":[{k:v for k,v in asdict(c).items() if k in fields} for c in expected]}
    if change == "schema": response["schema_version"] = 2
    if change == "boolean_schema": response["schema_version"] = True
    if change == "extra": response["extra"] = None
    if change == "not_list": response["candidates"] = {}
    if change == "identity": response["candidates"][0]["osm_id"] = 999
    if change == "boolean_id": response["candidates"][0]["osm_id"] = True
    if change == "unknown_type": response["candidates"][0]["object_type"] = "node"
    if change in {"name", "kind", "wikidata"}: response["candidates"][0]["wikidata_id" if change == "wikidata" else change] = "wrong"
    if change == "bank": response["candidates"][0]["bank"] = "left"
    if change == "duplicate": response["candidates"] *= 2
    if change == "order": response["candidates"].reverse()
    if change == "field": response["candidates"][0]["extra"] = 0
    def corrupt(command, mode, req, timeout, *, decoder): return decoder(response)
    monkeypatch.setattr(terminal_waterbodies, "_run", corrupt)
    with pytest.raises(ValueError): select(d, main, "source", "rust", "mock")


@pytest.mark.parametrize("mode", ["source", "mouth"])
def test_compare_detects_selection_loss_without_mutation(mode, monkeypatch):
    d, main = case_data("base"); before = deepcopy(d.to_overpass_json())
    def corrupt(command, mode, req, timeout, *, decoder): return decoder({"schema_version":1, "candidates":[]})
    monkeypatch.setattr(terminal_waterbodies, "_run", corrupt)
    with pytest.raises(ValueError, match="mismatch"): select(d, main, mode, "compare", "mock")
    assert d.to_overpass_json() == before


@pytest.mark.parametrize("case,mode", [("river", "source"), ("wetland", "mouth"), ("main_way", "source"), ("open_way", "source")])
def test_response_cannot_promote_ineligible_objects(case, mode, monkeypatch):
    d, main = case_data(case)
    obj = d.ways[100]
    kind = "river" if case == "river" else (None if case == "wetland" else "pond")
    candidate = {"object_type":"way", "osm_id":100, "name":obj.tags.get("name"),
                 "kind":kind, "bank":None, "wikidata_id":obj.tags.get("wikidata")}
    def corrupt(command, mode, req, timeout, *, decoder): return decoder({"schema_version":1, "candidates":[candidate]})
    monkeypatch.setattr(terminal_waterbodies, "_run", corrupt)
    with pytest.raises(ValueError, match="ineligible"): select(d, main, mode, "rust", "mock")


@pytest.mark.parametrize("mode", ["source", "mouth"])
def test_python_default_and_explicit_native_failure(mode, monkeypatch):
    d, main = case_data("base")
    def forbidden(*args, **kwargs): raise AssertionError("unexpected native execution")
    monkeypatch.setattr(terminal_waterbodies, "_run", forbidden)
    assert select(d, main, mode) is not None
    with pytest.raises(ValueError, match="unknown"): select(d, main, mode, "unknown")
    monkeypatch.undo()
    with pytest.raises(ValueError): select(d, main, mode, "rust", "/nonexistent/worker")


@pytest.mark.parametrize("case", ["no_command", "record"])
def test_reference_cli_guardrails(case, tmp_path):
    target = tmp_path / "reference.json"
    args = ["--check", str(fixtures.ROOT / "tests/fixtures/graph_reference.json"), "--waterbodies-backend", "rust"]
    if case == "record": args = ["--record", str(target), "--waterbodies-backend", "compare", "--rust-command", "unused"]
    result = subprocess.run([sys.executable, str(fixtures.ROOT / "scripts/check-graph-reference.py"), *args],
                            text=True, capture_output=True)
    assert result.returncode == 2
    assert not target.exists()


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_full_model_matches_frozen_reference(name, filename, river_id, old, backend, worker):
    data = reference.load_case(filename, old)
    if name == "equal_paths": del data.ways[13]
    frozen = json.loads((fixtures.ROOT / "tests/fixtures/graph_reference.json").read_text())
    actual = reference.snapshot(data, river_id, waterbodies_backend=backend, rust_command=worker)
    assert reference.differences(frozen["cases"][name]["output"], actual) == []


@pytest.mark.parametrize("case", ["base", "split_reversed", "wetland", "inner_contact"])
def test_real_pbf_full_model(case, worker, osmium, tmp_path):
    data, _ = case_data(case)
    data.nodes[2] = OsmNode(2, 3., 0.)
    data.ways[1] = OsmWay(1, [1,2], {"waterway":"river", "wikidata":"QTEST"})
    ring(data, 300, 2., 4., -1., 1., {"natural":"water", "water":"lake", "name":"Mündungssee"})
    pbf = fixtures.pbf_fixtures.make_pbf(data.to_overpass_json(), tmp_path / "terminal.pbf", osmium)
    # Wetland-only areas are not selected by the current regional importer.
    # Include this fixture explicitly without changing production filter scope.
    expressions = [*fixtures.REGIONAL_FILTER_EXPRESSIONS, "w/natural=wetland"]
    loaded = fixtures.load_pbf_dataset(pbf, osmium, expressions)
    graph = fixtures.build_graph(loaded, "QTEST")
    expected = fixtures.build_river_model(loaded, graph, "QTEST")
    assert expected.source_waterbody is not None
    assert expected.mouth_receiver is not None
    for backend in ["rust", "compare"]:
        actual = fixtures.build_river_model(loaded, graph, "QTEST", waterbodies_backend=backend, rust_command=worker)
        assert actual.as_dict() == expected.as_dict()


def test_full_model_terminal_selection_without_python_helpers(worker, monkeypatch):
    data, _ = case_data("split_reversed")
    data.nodes[2] = OsmNode(2, 3., 0.)
    data.ways[1] = OsmWay(1, [1,2], {"waterway":"river", "wikidata":"QTEST"})
    ring(data, 300, 2., 4., -1., 1., {"natural":"water", "name":"Mündungssee"})
    graph = fixtures.build_graph(data, "QTEST")
    expected = fixtures.build_river_model(data, graph, "QTEST")
    def forbidden(*args, **kwargs): raise AssertionError("Python terminal selection executed")
    for name in ["_point_in_ring", "_point_on_segment", "_closed_rings", "_relation_contains_node",
                 "find_source_waterbody_python", "find_mouth_waterbody_python"]:
        monkeypatch.setattr(sources, name, forbidden)
    actual = fixtures.build_river_model(data, graph, "QTEST", waterbodies_backend="rust", rust_command=worker)
    assert actual.as_dict() == expected.as_dict()
