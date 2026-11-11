"""Graph migration proof covers identity, iteration order and downstream models."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from native_pbf_helpers import read_pbf_graph_rust

from riverfahrplan.graph import build_graph
from riverfahrplan.graph_rust import _decode, assert_graph_equivalent, build_graph_rust
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


ROOT = Path(__file__).parents[1]
reference = module("native_graph_reference", ROOT / "scripts/check-graph-reference.py")
pbf_fixtures = module("native_graph_pbf", Path(__file__).with_name("test_catalogue_pbf.py"))


@pytest.fixture
def worker():
    command = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND")
    if not command:
        pytest.skip("optional Rust worker required")
    return str(Path(command).resolve())


@pytest.fixture
def osmium():
    command = os.environ.get("RIVERFAHRPLAN_TEST_OSMIUM_COMMAND") or shutil.which("osmium")
    if not command:
        pytest.skip("osmium required")
    return str(Path(command).resolve())


@pytest.mark.parametrize("field,intervals", [
    ("matched_km_range", lambda end: [0.05, end]),
    ("underground_main_sections", lambda end: [[0.05, end]]),
])
def test_reference_comparison_tolerates_rounding_in_kilometer_intervals(field, intervals):
    expected = {field: intervals(0.85)}
    assert reference.differences(expected, {field: intervals(0.85 + 5e-10)}) == []
    assert reference.differences(expected, {field: intervals(0.85 + 2e-9)})


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
def test_native_graph_and_full_model_match_frozen_reference(name, filename, river_id, old, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths":
        del dataset.ways[13]
    expected = build_graph(dataset, river_id)
    native = build_graph(dataset, river_id, backend="rust", rust_command=worker)
    assert_graph_equivalent(expected, native)
    actual = reference.snapshot(dataset, river_id, backend="rust", rust_command=worker)
    baseline = json.loads((ROOT / "tests/fixtures/graph_reference.json").read_text())
    assert reference.differences(baseline["cases"][name]["output"], actual) == []
    assert_graph_equivalent(expected, build_graph(dataset, river_id, backend="compare", rust_command=worker))


@pytest.mark.parametrize("filename,river_id", [
    ("simple_river.json", "QTEST"),
    ("multiway_side_stream.json", "QTEST"),
    ("multiway_side_stream.json", "R901"),
    ("rhumekanal_terminal_connections.json", "Q141637948"),
    ("muehlengraben_terminal_and_lake.json", "Q89992007"),
    ("graph_contract_edges.json", "R100"),
])
def test_graph_from_same_native_pbf_dataset_matches_python(filename, river_id, worker, osmium, tmp_path):
    path = pbf_fixtures.make_pbf(json.loads((ROOT / "tests/fixtures" / filename).read_text()), tmp_path / "input.pbf", osmium)
    dataset = load_pbf_dataset(path, osmium, REGIONAL_FILTER_EXPRESSIONS)
    expected = build_graph(dataset, river_id)
    actual = read_pbf_graph_rust([path], river_id, command=worker, osmium_command=osmium)
    assert_graph_equivalent(expected, actual)
    assert reference.differences(build_river_model(dataset, expected, river_id).as_dict(),
                                 build_river_model(dataset, actual, river_id).as_dict()) == []


def test_overlap_order_unicode_and_replaced_main_relation(worker, osmium, tmp_path):
    first = {"elements": [
        {"type": "node", "id": n, "lon": 10 + n * .001, "lat": 51} for n in [20, 21, 22]
    ] + [
        {"type": "way", "id": 30, "nodes": [20, 21], "tags": {"name": "\u2000Straße\u2000", "waterway": "stream"}},
        {"type": "way", "id": 31, "nodes": [21, 22], "tags": {"name": "STRASSE", "waterway": "stream"}},
    ]}
    second = {"elements": [
        {"type": "node", "id": 1, "lon": 10, "lat": 51},
        {"type": "node", "id": 20, "lon": 10.021, "lat": 51.001},
        {"type": "way", "id": 2, "nodes": [1, 20], "tags": {"name": "Straße", "waterway": "stream"}},
        {"type": "way", "id": 30, "nodes": [20, 1], "tags": {"name": "STRASSE", "waterway": "stream"}},
    ]}
    a = pbf_fixtures.make_pbf(first, tmp_path / "a.pbf", osmium)
    b = pbf_fixtures.make_pbf(second, tmp_path / "b.pbf", osmium)
    for paths in [[a, b], [b, a]]:
        dataset = OsmDataset()
        for path in paths:
            dataset.merge_dataset(load_pbf_dataset(path, osmium, REGIONAL_FILTER_EXPRESSIONS))
        assert_graph_equivalent(build_graph(dataset, "W2"),
            read_pbf_graph_rust(paths, "W2", command=worker, osmium_command=osmium))


def test_shuffled_way_order_and_main_edges_promoted_later(worker):
    rng = random.Random(18273)
    records = [{"type": "node", "id": n, "lon": 10 + n * .0001, "lat": 51 + (n % 5) * .0001} for n in range(1, 45)]
    ways = [
        {"type": "way", "id": 100 + n, "nodes": [n, n + 1], "tags": {"waterway": "stream", "wikidata": "Q1"}}
        for n in range(1, 44)
    ] + [
        {"type": "way", "id": 200 + n, "nodes": [n + 1, n, n + 1], "tags": {"waterway": "stream"}}
        for n in range(1, 44)
    ]
    for _ in range(12):
        rng.shuffle(ways)
        dataset = OsmDataset()
        dataset.merge_json({"elements": records + ways})
        expected = build_graph(dataset, "Q1")
        actual = build_graph_rust(dataset, "Q1", command=worker)
        assert_graph_equivalent(expected, actual)
        assert reference.differences(build_river_model(dataset, expected, "Q1").as_dict(),
                                     build_river_model(dataset, actual, "Q1").as_dict()) == []


def test_lengths_use_wgs84_without_python_geod(worker, monkeypatch):
    points = [(0, 0), (179.999, .0001), (-179.999, 0), (40, 89.999), (-140, -89.999), (10, 51)]
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": n + 1, "lon": lon, "lat": lat} for n, (lon, lat) in enumerate(points)
    ] + [{"type": "way", "id": 1, "nodes": list(range(1, 7)), "tags": {"waterway": "river", "wikidata": "Q1"}}]})
    expected = build_graph(dataset, "Q1")

    def forbidden(*args, **kwargs):
        raise AssertionError("Python graph construction used")

    monkeypatch.setattr("riverfahrplan.graph.GEOD", SimpleNamespace(inv=forbidden))
    monkeypatch.setattr("riverfahrplan.graph.determine_main_way_ids", forbidden)
    assert_graph_equivalent(expected, build_graph(dataset, "Q1", backend="rust", rust_command=worker))


def test_colliding_way_ids_keep_name_selection_and_relation_set_history(worker):
    rng = random.Random(41)
    ways = [{"type": "way", "id": 1 + 128*n, "nodes": [1, 2],
             "tags": {"waterway": "stream", "wikidata": "Q1", "name": str(n)}} for n in range(30)]
    nodes = [{"type": "node", "id": n, "lon": 10 + n*.001, "lat": 51} for n in (1, 2)]
    for roles in (False, True):
        for _ in range(3):
            rng.shuffle(ways)
            relations = [] if not roles else [{"type": "relation", "id": n + 1,
                "tags": {"type": "waterway", "waterway": "stream", "wikidata": "Q1"},
                "members": [{"type": "way", "ref": w["id"], "role": "side_stream" if i % 3 == n else "main_stream"}
                            for i, w in enumerate(ways)]} for n in range(2)]
            dataset = OsmDataset()
            dataset.merge_json({"elements": nodes + ways + relations})
            expected = build_graph(dataset, "Q1")
            actual = build_graph_rust(dataset, "Q1", command=worker)
            assert_graph_equivalent(expected, actual)
            assert reference.differences(build_river_model(dataset, expected, "Q1").as_dict(),
                                         build_river_model(dataset, actual, "Q1").as_dict()) == []


def test_untyped_members_connectors_roles_and_structure_relations(worker):
    tags = {
        10: {}, 11: {"highway": "footway"}, 12: {"waterway": "pressurised"},
        13: {"waterway": "pressurised"}, 14: {"waterway": "stream", "wikidata": "Q1"},
        15: {"waterway": "fish_pass", "name": "Fish"}, 16: {"waterway": "stream", "wikidata": "Q1"},
        17: {}, 18: {"waterway": "", "name": "Inherited"},
        19: {"waterway": "canal"}, 20: {"waterway": "stream"},
        21: {"future_key": "yes"}, 22: {"building": ""},
    }
    roles = {10: "", 11: "main_stream", 12: "main_stream", 14: "side_stream",
             16: "tributary", 17: "unknown", 18: "main_stream", 21: "main_stream", 22: "main_stream"}
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": n, "lon": 10+n*.001, "lat": 51} for n in range(1, 14)
    ] + [
        {"type": "way", "id": wid, "nodes": [wid-9, wid-8], "tags": value} for wid, value in tags.items()
    ] + [
        {"type": "relation", "id": 1, "tags": {"type": "waterway", "waterway": "stream", "wikidata": "Q1"},
         "members": [{"type": "way", "ref": wid, "role": role} for wid, role in roles.items()]},
        {"type": "relation", "id": 2, "tags": {"type": "waterway", "waterway": "weir", "wikidata": "Q1"},
         "members": [{"type": "way", "ref": 20, "role": "main_stream"}]},
    ]})
    actual = build_graph_rust(dataset, "Q1", command=worker)
    assert_graph_equivalent(build_graph(dataset, "Q1"), actual)
    rendered = set().union(*(e["way_ids"] for _, _, e in actual.graph.edges(data=True)))
    assert {10, 12, 14, 15, 16, 18, 19, 20, 21} <= rendered
    assert not {11, 13, 17, 22}.intersection(rendered)
    assert not {14, 16, 20}.intersection(actual.main_way_ids)
    assert build_graph_rust(dataset, "W15", command=worker).main_way_ids == set()


VALID = {"schema_version": 1, "node_order": [1, 2],
    "edges": [{"nodes": [1, 2], "length_m": 1.0, "way_ids": [3], "is_main": True}],
    "directed_votes": [{"nodes": [1, 2], "votes": 1}],
    "main_way_ids": [3], "main_edge_keys": [[1, 2]], "main_edge_order": [[1, 2]],
    "main_way_parts": {"direct": [3], "included": [], "excluded": []}}


@pytest.mark.parametrize("mutate", [
    lambda v: v.update(schema_version=True),
    lambda v: v.update(node_order=[2, 1]),
    lambda v: v.update(main_edge_order=[]),
    lambda v: v.update(main_way_parts={"direct": [], "included": [], "excluded": []}),
    lambda v: v.update(main_edge_keys=[[2, 1]]),
    lambda v: v.update(directed_votes=[]),
    lambda v: v["edges"][0].update(length_m=float("nan")),
    lambda v: v["edges"][0].update(length_m=True),
    lambda v: v["edges"][0].update(is_main=False),
    lambda v: v["edges"][0].update(way_ids=[True]),
    lambda v: v["directed_votes"][0].update(votes=True),
    lambda v: v["edges"].append(copy.deepcopy(v["edges"][0])),
])
def test_malformed_output_rejected(mutate):
    value = copy.deepcopy(VALID)
    mutate(value)
    with pytest.raises(ValueError):
        _decode(value)


def test_compare_detects_adjacency_change():
    a, b = _decode(copy.deepcopy(VALID)), _decode(copy.deepcopy(VALID))
    a.graph.add_edge(1, 4, length_m=1.0, way_ids={4}, is_main=False)
    a.graph.add_edge(1, 5, length_m=1.0, way_ids={5}, is_main=False)
    b.graph.add_edge(1, 5, length_m=1.0, way_ids={5}, is_main=False)
    b.graph.add_edge(1, 4, length_m=1.0, way_ids={4}, is_main=False)
    with pytest.raises(ValueError, match="order"):
        assert_graph_equivalent(a, b)


@pytest.mark.parametrize("payload", [
    {"schema_version": 5, "river_id": "Q1", "nodes": [], "ways": [], "relations": []},
    {"schema_version": 6, "river_id": "", "nodes": [], "ways": [], "relations": []},
    {"schema_version": 6, "river_id": "Q1", "nodes": [{"id": 1, "lon": 0, "lat": 91}], "ways": [], "relations": []},
    {"schema_version": 6, "river_id": "Q1", "nodes": [{"id": 1, "lon": 0, "lat": 0}] * 2, "ways": [], "relations": []},
])
def test_native_rejects_invalid_requests(payload, worker):
    result = subprocess.run([worker, "--graph"], input=json.dumps(payload), capture_output=True, text=True)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr


def test_worker_failure_and_timeout_do_not_fallback(tmp_path):
    dataset = reference.load_case("simple_river.json")
    script = tmp_path / "worker.py"
    script.write_text("import sys\nprint('failure', file=sys.stderr)\nsys.exit(2)\n")
    command = [sys.executable, str(script)]
    with pytest.raises(ValueError, match="failure"):
        build_graph_rust(dataset, "QTEST", command=command)
    script.write_text("import time\ntime.sleep(30)\n")
    with pytest.raises(ValueError, match="timed out"):
        build_graph_rust(dataset, "QTEST", command=command, timeout=.05)


def test_timeout_stops_worker_descendants(tmp_path):
    if sys.platform != "linux":
        pytest.skip("Linux /proc required")
    pidfile = tmp_path / "child.pid"
    child = ('from pathlib import Path; import time; '
             f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)')
    script = tmp_path / "worker.py"
    script.write_text('import sys, subprocess\nsys.stdin.read()\n'
                      f'subprocess.Popen([sys.executable,"-c",{child!r}]).wait()\n')
    dataset = reference.load_case("simple_river.json")
    with pytest.raises(ValueError, match="timed out"):
        build_graph_rust(dataset, "QTEST", command=[sys.executable, str(script)], timeout=1)
    stat = Path("/proc") / pidfile.read_text() / "stat"
    # The killed descendant can disappear between opening and reading /proc.
    try:
        state = stat.read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, "Z"}


def test_native_cannot_overwrite_python_reference(tmp_path):
    target = tmp_path / "reference.json"
    target.write_text("keep")
    with pytest.raises(SystemExit) as error:
        reference.main(["--record", str(target), "--backend", "rust", "--rust-command", "worker"])
    assert error.value.code == 2
    assert target.read_text() == "keep"
