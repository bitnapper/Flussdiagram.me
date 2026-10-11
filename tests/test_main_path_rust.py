"""Native main selection must preserve exact topology and tie decisions."""
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys

import networkx as nx
import pytest

from riverfahrplan.graph import GraphResult, build_graph, edge_key, select_main_path
from riverfahrplan.graph_rust import read_pbf_graph_rust
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.main_path_rust import assert_selection_equivalent, select_main_path_rust
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset

SPEC = importlib.util.spec_from_file_location("path_graph_fixtures", Path(__file__).with_name("test_graph_rust.py"))
fixtures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixtures)
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium


def graph_result(edges, votes=(), side_edges=()):
    graph, directions, main_edges = nx.Graph(), nx.DiGraph(), set()
    for a, b, length in edges:
        graph.add_edge(a, b, length_m=float(length), way_ids={1}, is_main=True)
        main_edges.add(edge_key(a, b))
    for a, b, length in side_edges:
        graph.add_edge(a, b, length_m=float(length), way_ids={2}, is_main=False)
    directions.add_nodes_from(graph)
    for a, b, count in votes:
        directions.add_edge(a, b, votes=count)
    return GraphResult(graph, directions, {1}, main_edges)


@pytest.mark.parametrize("name,filename,river_id,old", reference.CASES)
@pytest.mark.parametrize("graph_backend", ["python", "rust"])
def test_full_models_match_frozen_reference(name, filename, river_id, old, graph_backend, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths":
        del dataset.ways[13]
    graph = build_graph(dataset, river_id, backend=graph_backend, rust_command=worker)
    expected = select_main_path(graph)
    actual = select_main_path(graph, backend="rust", rust_command=worker)
    assert_selection_equivalent(expected, actual)
    assert_selection_equivalent(expected, select_main_path(graph, backend="compare", rust_command=worker))
    baseline = json.loads((fixtures.ROOT / "tests/fixtures/graph_reference.json").read_text())
    output = reference.snapshot(dataset, river_id, backend=graph_backend,
                                 path_backend="rust", rust_command=worker)
    assert reference.differences(baseline["cases"][name]["output"], output) == []


@pytest.mark.parametrize("filename,river_id", [
    ("simple_river.json", "QTEST"),
    ("multiway_side_stream.json", "QTEST"),
    ("multiway_side_stream.json", "R901"),
    ("rhumekanal_terminal_connections.json", "Q141637948"),
    ("muehlengraben_terminal_and_lake.json", "Q89992007"),
    ("graph_contract_edges.json", "R100"),
])
def test_native_pbf_graph_then_native_selection_matches_python_model(filename, river_id, worker, osmium, tmp_path):
    source = fixtures.pbf_fixtures.make_pbf(json.loads((fixtures.ROOT / "tests/fixtures" / filename).read_text()), tmp_path / "input.pbf", osmium)
    dataset = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    native = read_pbf_graph_rust([source], river_id, command=worker, osmium_command=osmium)
    expected = build_river_model(dataset, build_graph(dataset, river_id), river_id).as_dict()
    actual = build_river_model(dataset, native, river_id, path_backend="rust", rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []


@pytest.mark.parametrize("edges,votes,side_edges", [
    ([(90, 80, 3), (1, 2, 1), (2, 3, 1)], [], []),
    ([(1, 2, 2), (3, 4, 2)], [], []),
    ([(1, 2, 0), (2, 3, 0)], [], []),
    ([(1, 2, 1), (2, 3, 1), (3, 1, 1)], [(1, 2, 1), (2, 3, 1), (3, 1, 1)], []),
    ([(1, 2, 1), (1, 3, 1), (2, 4, 1), (3, 4, 1)], [(1, 2, 1), (1, 3, 1)], []),
    ([(1, 2, 1), (2, 3, 1)], [(1, 2, 1), (2, 1, 1), (2, 3, 1), (3, 2, 1)], []),
    ([(1, 2, 1), (2, 3, 1)], [(99, 1, 100), (1, 3, 100)], [(1, 3, .01)]),
    ([(1, 2, 1e16), (2, 3, 1), (3, 4, 1), (20, 21, 1e16)], [], []),
    ([(9007199254740993, 129, 1), (129, 257, 1), (5, 6, .1), (6, 7, .1), (7, 8, .1)], [], []),
])
def test_weighted_components_loops_ties_and_side_shortcuts(edges, votes, side_edges, worker):
    result = graph_result(edges, votes, side_edges)
    assert_selection_equivalent(select_main_path(result), select_main_path_rust(result, command=worker))


def test_random_weighted_graphs_and_orders_match_exactly(worker):
    rng = random.Random(92451)
    for _ in range(80):
        nodes = [9007199254740993 + 128*n for n in range(rng.randrange(4, 20))]
        pairs = [(a, b, rng.choice([0., 1., 2., 3., 5.]))
                 for i, a in enumerate(nodes) for b in nodes[i+1:] if rng.random() < .17]
        if not pairs:
            pairs = [(nodes[0], nodes[1], 1.)]
        rng.shuffle(pairs)
        votes = [(b, a, rng.randrange(1, 4)) if rng.random() < .5 else (a, b, rng.randrange(1, 4))
                 for a, b, _ in pairs]
        result = graph_result(pairs, votes)
        assert_selection_equivalent(select_main_path(result), select_main_path_rust(result, command=worker))


def test_selection_does_not_call_python_component_or_path_algorithms(worker, monkeypatch):
    result = graph_result([(1, 2, 1), (2, 3, 1), (20, 21, .5)], [(1, 2, 1), (2, 3, 1)])
    expected = select_main_path(result)

    def forbidden(*args, **kwargs):
        raise AssertionError("Python selection algorithm called")

    for name in ("main_component", "choose_mouth", "main_path"):
        monkeypatch.setattr("riverfahrplan.graph." + name, forbidden)
    for name in ("connected_components", "shortest_path", "single_source_dijkstra_path_length"):
        monkeypatch.setattr(nx, name, forbidden)
    assert_selection_equivalent(expected, select_main_path(result, backend="rust", rust_command=worker))


def test_no_main_edges_fail_in_both_backends(worker):
    result = graph_result([], side_edges=[(1, 2, 1)])
    for backend in ("python", "rust", "compare"):
        with pytest.raises(ValueError, match="No main-river edges"):
            select_main_path(result, backend=backend, rust_command=worker)


@pytest.mark.parametrize("mode,payload", [
    ("--main-components", {"schema_version": 7, "edges": []}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 1], "length_m": 1}]}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 2], "length_m": -1}]}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 2], "length_m": 1}, {"nodes": [2, 1], "length_m": 1}]}),
    ("--main-components", {"schema_version": 8, "edges": [], "unexpected": True}),
    ("--main-path", {"schema_version": 8, "components": [], "sum_mode": "plain", "directed_votes": []}),
    ("--main-path", {"schema_version": 9, "components": [], "sum_mode": "unknown", "directed_votes": []}),
    ("--main-path", {"schema_version": 9, "components": [{"node_order": [1, 2], "adjacency": [[{"node": 2, "length_m": 1}], []]}], "sum_mode": "plain", "directed_votes": []}),
])
def test_native_rejects_invalid_request(mode, payload, worker):
    output = subprocess.run([worker, mode], input=json.dumps(payload), capture_output=True, text=True, timeout=10)
    assert output.returncode == 1 and output.stdout == "" and output.stderr


@pytest.mark.parametrize("failure", ["version", "missing", "overlap", "index", "mouth", "path", "exit"])
def test_bad_protocol_output_is_visible_without_fallback(failure, tmp_path):
    first = {"schema_version": 1, "components": [[1, 2, 3]]}
    second = {"schema_version": 1, "component_index": 0, "component_weight_m": 2.0,
              "mouth_node_id": 1, "path_node_ids": [1, 2, 3]}
    if failure == "version": first["schema_version"] = True
    if failure == "missing": first["components"] = [[1, 2]]
    if failure == "overlap": first["components"] = [[1, 2, 3], [3]]
    if failure == "index": second["component_index"] = True
    if failure == "mouth": second["mouth_node_id"] = 3
    if failure == "path": second["path_node_ids"] = [1, 3]
    script = tmp_path / "worker.py"
    script.write_text("import json,sys\nsys.stdin.read()\n" +
        ("print('selector crash',file=sys.stderr)\nsys.exit(2)\n" if failure == "exit" else
         f"print(json.dumps({first!r} if sys.argv[1]=='--main-components' else {second!r}))\n"))
    with pytest.raises(ValueError, match="Rust-Graph"):
        select_main_path_rust(graph_result([(1, 2, 1), (2, 3, 1)]), command=[sys.executable, str(script)])


def test_native_path_backend_cannot_refresh_python_reference(tmp_path):
    target = tmp_path / "reference.json"
    target.write_text("keep")
    with pytest.raises(SystemExit):
        reference.main(["--record", str(target), "--path-backend", "rust", "--rust-command", "worker"])
    assert target.read_text() == "keep"
