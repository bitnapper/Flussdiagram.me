"""Downstream dam alignment, stable ties, strict transport and model parity."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import subprocess

import pytest

from riverfahrplan import dam_boundaries, passages
from riverfahrplan.model import RiverEvent, RiverPassage

spec = importlib.util.spec_from_file_location(
    "dam_graph_fixtures", Path(__file__).with_name("test_graph_rust.py"))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference


def passage(node=1, lower=1., upper=2., kind="way", ident=100):
    return RiverPassage(kind, ident, "reservoir", "See 🦖", node, node + 1, lower, upper)


def event(nodes=(1,), kind="dam"):
    return RiverEvent(None, 8., kind, "Staumauer 🐈", object_type="relation", osm_id=2**60,
                      match_method="shared_main_nodes", matched_node_ids=list(nodes),
                      matched_km_range=[7., 9.], side_distance_km=2., side_route_index=3)


@pytest.mark.parametrize("backend", ["rust", "compare"])
@pytest.mark.parametrize("case", ["empty", "unmatched", "weir", "node", "shortest", "type",
                                   "id", "duplicate_ids", "node_order", "passage_order",
                                   "zero", "large_ids", "duplicate_nodes", "negative_km"])
def test_alignment(case, backend, worker):
    events, water = [event()], [passage()]
    if case == "empty": events, water = [], []
    if case == "unmatched": events[0].matched_node_ids = [9]
    if case == "weir": events[0].kind = "weir"
    if case == "node": events[0].object_type = "node"; events[0].node_id = 1
    if case == "shortest": water.append(passage(lower=1.5, upper=1.75, ident=999))
    if case == "type": water.append(passage(lower=4., upper=5., kind="relation", ident=999))
    if case == "id": water.append(passage(lower=4., upper=5., ident=99))
    if case == "duplicate_ids": water.append(passage(lower=4., upper=4.5))
    if case == "node_order":
        water.append(passage(node=3, lower=4., upper=5.))
        events[0].matched_node_ids = [3, 1]
    if case == "passage_order": water.append(passage(lower=4., upper=5.))
    if case == "zero": water.append(passage(lower=0., upper=0.))
    if case == "large_ids":
        water[0].downstream_node_id = 2**60
        water[0].osm_id = 2**61
        events[0].matched_node_ids = [2**60]
    if case == "duplicate_nodes": events[0].matched_node_ids *= 3
    if case == "negative_km": water = [passage(lower=-2., upper=-1.)]
    events += [event(kind="weir"), event(nodes=(999,))]
    original, water_before = deepcopy(events), deepcopy(water)
    expected = deepcopy(events)
    passages.snap_dams_to_passage_boundaries_python(expected, water)
    assert passages.snap_dams_to_passage_boundaries(
        events, water, backend=backend, rust_command=worker) is None
    assert events == expected
    assert water == water_before
    for before, after in zip(original, events):
        assert {k: v for k, v in vars(before).items() if k not in {
            "km", "match_method", "boundary_object_type", "boundary_osm_id"}} == {
            k: v for k, v in vars(after).items() if k not in {
                "km", "match_method", "boundary_object_type", "boundary_osm_id"}}


def test_reproducible_varied_boundary_choices(worker):
    rng = random.Random(20261012)
    for _ in range(100):
        water = [passage(node=rng.randrange(5), lower=float(rng.randrange(8)),
                         kind=rng.choice(["way", "relation"]), ident=rng.randrange(4))
                 for _ in range(rng.randrange(12))]
        for p in water: p.upstream_km = p.downstream_km + rng.choice([0., .125, 1., 2.])
        events = [event(nodes=[rng.randrange(7) for _ in range(rng.randrange(6))],
                        kind=rng.choice(["dam", "weir", "mouth"])) for _ in range(8)]
        expected = deepcopy(events)
        passages.snap_dams_to_passage_boundaries_python(expected, water)
        passages.snap_dams_to_passage_boundaries(events, water, backend="compare", rust_command=worker)
        assert events == expected


def test_native_alignment_does_not_call_python(worker, monkeypatch):
    def forbidden(*args): raise AssertionError("Python alignment used")
    monkeypatch.setattr(passages, "snap_dams_to_passage_boundaries_python", forbidden)
    events = [event()]
    passages.snap_dams_to_passage_boundaries(events, [passage()], backend="rust", rust_command=worker)
    assert events[0].km == 1.


@pytest.mark.parametrize("answer", [
    {}, {"schema_version": True, "updates": []}, {"schema_version": 2, "updates": []},
    {"schema_version": 1, "updates": []},
    {"schema_version": 1, "updates": [{"event_index": True, "passage_index": 0}]},
    {"schema_version": 1, "updates": [{"event_index": -1, "passage_index": 0}]},
    {"schema_version": 1, "updates": [{"event_index": 0, "passage_index": 99}]},
    {"schema_version": 1, "updates": [{"event_index": 0, "passage_index": 1}]},
    {"schema_version": 1, "updates": [{"event_index": 0, "passage_index": 0, "km": 0}]},
    {"schema_version": 1, "updates": [{"event_index": 0, "passage_index": 0}] * 2},
])
def test_invalid_response_is_atomic(answer, monkeypatch):
    def fake(command, mode, request, timeout, *, decoder): return decoder(answer)
    monkeypatch.setattr(dam_boundaries, "_run", fake)
    events = [event()]
    before = deepcopy(events)
    with pytest.raises(ValueError):
        dam_boundaries.snap_dams(events, [passage(), passage(node=99)], backend="rust", rust_command="unused")
    assert events == before


def test_compare_detects_wrong_eligible_choice_without_mutation(monkeypatch):
    def fake(command, mode, request, timeout, *, decoder):
        return decoder({"schema_version": 1, "updates": [{"event_index": 0, "passage_index": 1}]})
    monkeypatch.setattr(dam_boundaries, "_run", fake)
    events, water = [event()], [passage(upper=1.5), passage(lower=4., upper=5.)]
    before = deepcopy(events)
    with pytest.raises(ValueError, match="mismatch"):
        dam_boundaries.snap_dams(events, water, backend="compare", rust_command="unused")
    assert events == before


@pytest.mark.parametrize("field,value", [
    ("object_type", "node"), ("osm_id", True), ("osm_id", 2**63),
    ("downstream_node_id", 1.5), ("downstream_km", float("nan")),
    ("upstream_km", float("inf")), ("upstream_km", 0.),
])
def test_invalid_input(field, value):
    p = passage()
    setattr(p, field, value)
    with pytest.raises(ValueError, match="invalid dam boundary"):
        dam_boundaries.snap_dams([event()], [p], backend="rust")


def test_backend_errors_are_atomic():
    events = [event()]
    before = deepcopy(events)
    for backend in ["unknown", "rust", "compare"]:
        with pytest.raises(ValueError):
            dam_boundaries.snap_dams(events, [passage()], backend=backend)
        assert events == before


@pytest.mark.parametrize("change", ["schema", "unknown", "field", "boolean_id", "reversed", "infinite"])
def test_native_request_rejection(change, worker):
    request = {"schema_version": 16, "events": [{"kind": "dam", "matched_node_ids": [1]}],
               "passages": [{"object_type": "way", "osm_id": 2, "downstream_node_id": 1,
                             "downstream_km": 1., "upstream_km": 2.}]}
    if change == "schema": request["schema_version"] = 15
    if change == "unknown": request["extra"] = 0
    if change == "field": request["events"][0]["extra"] = 0
    if change == "boolean_id": request["passages"][0]["osm_id"] = True
    if change == "reversed": request["passages"][0]["upstream_km"] = 0.
    if change == "infinite": request["passages"][0]["downstream_km"] = float("inf")
    result = subprocess.run([worker, "--dam-boundaries"], input=json.dumps(request),
                            text=True, capture_output=True)
    assert result.returncode != 0
    assert not result.stdout


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
def test_full_model(name, filename, river_id, old, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths": del dataset.ways[13]
    frozen = json.loads((fixtures.ROOT / "tests/fixtures/graph_reference.json").read_text())
    for backend in ["rust", "compare"]:
        actual = reference.snapshot(dataset, river_id, dam_backend=backend, rust_command=worker)
        assert reference.differences(frozen["cases"][name]["output"], actual) == []


@pytest.mark.parametrize("mapping", ["way", "relation", "node"])
def test_real_pbf_alignment(mapping, worker, osmium, tmp_path):
    from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
    elements = [{"type": "node", "id": ident, "lon": lon, "lat": lat, "tags": {}}
                for ident, lon, lat in [(1, 10., 50.), (2, 10., 50.01), (3, 10., 50.02),
                                        (4, 10., 50.03), (10, 9.99, 50.01), (11, 9.99, 50.02)]]
    elements += [
        {"type": "way", "id": 100, "nodes": [4, 3, 2, 1],
         "tags": {"waterway": "river", "wikidata": "QTEST", "name": "Fluss"}},
        {"type": "way", "id": 600, "nodes": [2, 10, 11, 3, 2],
         "tags": {"natural": "water", "water": "reservoir", "name": "See"}},
    ]
    if mapping == "node": elements[1]["tags"] = {"waterway": "dam"}
    else:
        elements.append({"type": "way", "id": 500, "nodes": [2, 3],
                         "tags": {"waterway": "dam"}})
        if mapping == "relation":
            elements.append({"type": "relation", "id": 700, "tags": {"waterway": "dam"},
                             "members": [{"type": "way", "ref": 500, "role": ""}]})
    pbf = fixtures.pbf_fixtures.make_pbf({"elements": elements}, tmp_path / "dams.pbf", osmium)
    data = load_pbf_dataset(pbf, osmium_command=osmium, expressions=REGIONAL_FILTER_EXPRESSIONS)
    graph = fixtures.build_graph(data, "QTEST")
    expected = fixtures.build_river_model(data, graph, "QTEST")
    for backend in ["rust", "compare"]:
        actual = fixtures.build_river_model(data, graph, "QTEST", dam_backend=backend,
                                            structure_backend="compare", rust_command=worker)
        assert actual.as_dict() == expected.as_dict()
        dam = next(e for e in actual.events if e.kind == "dam")
        assert dam.object_type == mapping
        if mapping == "node":
            # Direct node events have no matched_node_ids in the current model.
            assert dam.match_method is None
            assert dam.boundary_osm_id is None
        else:
            assert dam.match_method == "passage_downstream_boundary"
            assert dam.boundary_osm_id == 600
        assert dam.km == actual.passages[0].downstream_km
