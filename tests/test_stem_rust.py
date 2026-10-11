"""Terminal-parent proof must precede distances without changing full models."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys

import networkx as nx
import pytest

from riverfahrplan.graph import build_graph, select_main_path
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmNode, OsmRelation, OsmWay
from riverfahrplan.stem_rust import stem_positions, terminal_context_rust
from riverfahrplan.terminal_connections import returning_waterway_context
from riverfahrplan.water_features import waterway_relation_index


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


fixtures = module('stem_graph_fixtures', 'test_graph_rust.py')
terminals = module('stem_terminal_fixtures', 'test_terminal_connections.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium


@pytest.mark.parametrize('name,filename,river_id,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_complete_native_chain_matches_frozen_models(name, filename, river_id, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == 'equal_paths':
        del dataset.ways[13]
    before = copy.deepcopy(dataset.to_overpass_json())
    actual = reference.snapshot(dataset, river_id, backend=backend, path_backend=backend,
                                stem_backend=backend, rust_command=worker)
    baseline = json.loads((fixtures.ROOT / 'tests/fixtures/graph_reference.json').read_text())
    assert reference.differences(baseline['cases'][name]['output'], actual) == []
    assert dataset.to_overpass_json() == before


@pytest.mark.parametrize('filename,river_id', [
    ('simple_river.json', 'QTEST'), ('multiway_side_stream.json', 'QTEST'),
    ('multiway_side_stream.json', 'R901'), ('rhumekanal_terminal_connections.json', 'Q141637948'),
    ('muehlengraben_terminal_and_lake.json', 'Q89992007'), ('graph_contract_edges.json', 'R100'),
])
def test_pbf_to_graph_selection_and_positions_match_full_python_model(filename, river_id, worker, osmium, tmp_path):
    from riverfahrplan.graph_rust import read_pbf_graph_rust
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    source = fixtures.pbf_fixtures.make_pbf(json.loads((fixtures.ROOT / 'tests/fixtures' / filename).read_text()),
                                            tmp_path / 'input.pbf', osmium)
    dataset = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    graph = read_pbf_graph_rust([source], river_id, command=worker, osmium_command=osmium)
    expected = build_river_model(dataset, build_graph(dataset, river_id), river_id).as_dict()
    actual = build_river_model(dataset, graph, river_id, path_backend='rust', stem_backend='rust', rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []


@pytest.mark.parametrize('change', ['normal', 'reversed', 'contact', 'incomplete', 'direction', 'multiple',
                                   'overlap', 'alternate', 'alternate_contact', 'unnamed', 'missing',
                                   'lake_source', 'lake_mouth', 'conflicting_identity', 'untyped'])
def test_terminal_proofs_and_diagnostics_match_exactly(change, worker):
    dataset = terminals.dataset(reverse=change == 'reversed')
    if change == 'contact': dataset.ways[20].node_ids = [4, 1, 2, 6, 3, 5]
    if change == 'incomplete': dataset.ways[20].node_ids = [1, 6, 3, 5]
    if change == 'direction': dataset.ways[20].node_ids = [4, 1, 6, 3, 6, 1, 5]
    if change == 'multiple':
        dataset.ways[21] = OsmWay(21, [4, 1, 6, 3, 5], {'waterway': 'river', 'wikidata': 'Q3'})
        dataset.relations[201] = OsmRelation(201, {'waterway': 'river', 'wikidata': 'Q3'}, [{'type': 'way', 'ref': 21}])
    if change == 'overlap': dataset.relations[200].members.append({'type': 'way', 'ref': 10})
    if change in {'alternate', 'alternate_contact'}:
        dataset.ways[21] = OsmWay(21, [1, 2 if change == 'alternate_contact' else 7, 6], {'waterway': 'river', 'wikidata': 'Q2'})
        dataset.relations[200].members.append({'type': 'way', 'ref': 21, 'role': 'side_stream'})
    if change == 'unnamed':
        graph = build_graph(dataset, 'Q1')
        del dataset.relations[100]
        for wid in [10, 11]: dataset.ways[wid].tags = {'waterway': 'stream'}
    if change == 'missing': del dataset.nodes[6]
    if change == 'conflicting_identity': dataset.ways[20].tags['wikidata'] = 'QOTHER'
    if change == 'untyped': dataset.ways[10].tags.pop('waterway')
    if change in {'lake_source', 'lake_mouth'}:
        node = dataset.nodes[1 if change == 'lake_source' else 3]
        for nid, dx, dy in [(101, -.001, -.001), (102, .001, -.001), (103, .001, .001), (104, -.001, .001)]:
            dataset.nodes[nid] = OsmNode(nid, node.lon + dx, node.lat + dy)
        dataset.ways[90] = OsmWay(90, [101, 102, 103, 104, 101], {'natural': 'water', 'water': 'reservoir'})
    if change != 'unnamed':
        graph = build_graph(dataset, 'Q1')
    main, _, path = select_main_path(graph)
    index = waterway_relation_index(dataset)
    expected = returning_waterway_context(dataset, graph, main, path, index)
    assert returning_waterway_context(dataset, graph, main, path, index, backend='rust', rust_command=worker) == expected
    assert returning_waterway_context(dataset, graph, main, path, index, backend='compare', rust_command=worker) == expected
    expected_model = build_river_model(dataset, graph, 'Q1').as_dict()
    actual = build_river_model(dataset, graph, 'Q1', stem_backend='rust', rust_command=worker).as_dict()
    assert reference.differences(expected_model, actual) == []


def test_parent_route_equal_hop_order_is_preserved(worker):
    rng = random.Random(47332)
    for _ in range(50):
        dataset = terminals.dataset()
        del dataset.ways[20]
        pairs = [(4, 1), (1, 6), (6, 3), (1, 7), (7, 3), (3, 5)]
        rng.shuffle(pairs)
        ids = [9007199254740993 + 128*n for n in range(len(pairs))]
        for wid, pair in zip(ids, pairs):
            dataset.ways[wid] = OsmWay(wid, list(pair), {'waterway': 'river', 'wikidata': 'Q2'})
        rng.shuffle(ids)
        dataset.relations[200].members = [{'type': 'way', 'ref': wid} for wid in ids]
        graph = build_graph(dataset, 'Q1')
        main, _, path = select_main_path(graph)
        index = waterway_relation_index(dataset)
        expected = returning_waterway_context(dataset, graph, main, path, index)
        assert expected[0] is not None
        assert terminal_context_rust(dataset, graph, main, path, index, command=worker) == expected


@pytest.mark.parametrize('waterway', ['river', 'stream', 'canal', 'drain', 'ditch', 'tidal_channel',
                                     'fairway', 'fish_pass', 'wadi', 'flowline', 'pressurised'])
def test_terminal_identity_rule_is_independent_of_target_type(waterway, worker):
    dataset = terminals.dataset(reverse=True)
    for wid in [10, 11]: dataset.ways[wid].tags['waterway'] = waterway
    dataset.relations[100].tags['waterway'] = waterway
    graph = build_graph(dataset, 'Q1')
    main, _, path = select_main_path(graph)
    index = waterway_relation_index(dataset)
    expected = returning_waterway_context(dataset, graph, main, path, index)
    assert terminal_context_rust(dataset, graph, main, path, index, command=worker) == expected


def test_standing_water_overrides_ambiguous_parent_diagnostics(worker):
    dataset = terminals.dataset()
    dataset.ways[20].node_ids = [4, 1, 2, 6, 3, 5]
    for nid, lon, lat in [(101, 9.999, 50.999), (102, 10.001, 50.999),
                           (103, 10.001, 51.001), (104, 9.999, 51.001)]:
        dataset.nodes[nid] = OsmNode(nid, lon, lat)
    dataset.ways[90] = OsmWay(90, [101, 102, 103, 104, 101], {'natural': 'water', 'water': 'reservoir'})
    graph = build_graph(dataset, 'Q1')
    main, _, path = select_main_path(graph)
    index = waterway_relation_index(dataset)
    assert returning_waterway_context(dataset, graph, main, path, index) == (None, [])
    assert terminal_context_rust(dataset, graph, main, path, index, command=worker) == (None, [])


@pytest.mark.parametrize('lengths', [[0., 0.], [.1, .2, .3], [1e16, 1., 1.], [9., 1., 5., 2.]])
@pytest.mark.parametrize('reverse', [False, True])
def test_orientation_then_sequential_distances_not_shortcuts_or_compensated_sums(lengths, reverse, worker):
    path = [9007199254740993 + n for n in range(len(lengths)+1)]
    graph = nx.Graph()
    graph.add_weighted_edges_from([(a, b, length) for a, b, length in zip(path, path[1:], lengths)], weight='length_m')
    graph.add_edge(path[0], path[-1], length_m=.0001)
    context = {'mouth_node_id': path[-1]} if reverse else None
    expected = stem_positions(graph, path, context)
    assert stem_positions(graph, path, context, backend='rust', rust_command=worker) == expected
    assert stem_positions(graph, path, context, backend='compare', rust_command=worker) == expected
    assert list(expected[1]) == (list(reversed(path)) if reverse else path)


def test_native_terminal_and_distances_do_not_call_python_algorithms(monkeypatch, worker):
    from riverfahrplan import terminal_connections, stem_rust
    dataset = terminals.dataset(reverse=True)
    graph = build_graph(dataset, 'Q1')
    main, _, path = select_main_path(graph)
    index = waterway_relation_index(dataset)
    expected = returning_waterway_context(dataset, graph, main, path, index)
    positions = stem_positions(main, path, expected[0])
    def forbidden(*args, **kwargs): raise AssertionError('Python reference called')
    monkeypatch.setattr(terminal_connections, '_returning_waterway_context_python', forbidden)
    monkeypatch.setattr(stem_rust, 'stem_positions_python', forbidden)
    monkeypatch.setattr(nx, 'has_path', forbidden)
    monkeypatch.setattr(nx, 'shortest_path', forbidden)
    actual = returning_waterway_context(dataset, graph, main, path, index, backend='rust', rust_command=worker)
    assert actual == expected
    assert stem_positions(main, path, actual[0], backend='rust', rust_command=worker) == positions


@pytest.mark.parametrize('change', ['schema', 'duplicate', 'length', 'negative', 'mouth', 'overflow', 'extra'])
def test_invalid_native_position_requests_fail_visibly(change, worker):
    request = {'schema_version': 11, 'path': [1, 2, 3], 'edge_lengths_m': [1., 2.], 'terminal_mouth_node_id': None}
    if change == 'schema': request['schema_version'] = 10
    if change == 'duplicate': request['path'] = [1, 2, 1]
    if change == 'length': request['edge_lengths_m'] = [1.]
    if change == 'negative': request['edge_lengths_m'] = [-1., 2.]
    if change == 'mouth': request['terminal_mouth_node_id'] = 2
    if change == 'overflow': request['edge_lengths_m'] = [1e308, 1e308]
    if change == 'extra': request['unexpected'] = True
    result = subprocess.run([worker, '--stem-positions'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert result.returncode == 1 and result.stdout == '' and result.stderr


@pytest.mark.parametrize('change', ['schema', 'path', 'edge', 'duplicate_way', 'membership', 'relation', 'extra'])
def test_invalid_native_terminal_requests_fail_visibly(change, monkeypatch, worker):
    from riverfahrplan import stem_rust
    dataset = terminals.dataset()
    graph = build_graph(dataset, 'Q1'); main, _, path = select_main_path(graph)
    requests = []
    original = stem_rust._run
    def capture(command, mode, request, *args, **kwargs):
        requests.append(copy.deepcopy(request))
        return original(command, mode, request, *args, **kwargs)
    monkeypatch.setattr(stem_rust, '_run', capture)
    terminal_context_rust(dataset, graph, main, path, waterway_relation_index(dataset), command=worker)
    request = requests[0]
    if change == 'schema': request['schema_version'] = 9
    if change == 'path': request['path'] = [1, 3]
    if change == 'edge': request['main_edges'].append([1, 99])
    if change == 'duplicate_way': request['ways'].append(request['ways'][0])
    if change == 'membership': request['memberships'][0]['relation_ids'] = [999]
    if change == 'relation': request['relations'][0]['main_way_ids'] = [999]
    if change == 'extra': request['unexpected'] = True
    result = subprocess.run([worker, '--terminal-context'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert result.returncode == 1 and result.stdout == '' and result.stderr


@pytest.mark.parametrize('change', ['schema', 'candidate', 'relation', 'route', 'contacts', 'extra'])
def test_bad_terminal_responses_are_visible_without_fallback(change, tmp_path):
    response = {'schema_version': 1, 'has_candidates': True, 'diagnostics': [], 'context': {
        'relation_id': 200, 'source_node_id': 1, 'mouth_node_id': 3,
        'way_ids': [20], 'all_parent_way_ids': [20], 'route': [1, 6, 3]}}
    if change == 'schema': response['schema_version'] = True
    if change == 'candidate': response['has_candidates'] = False
    if change == 'relation': response['context']['relation_id'] = 999
    if change == 'route': response['context']['route'] = [1, 7, 3]
    if change == 'contacts': response['context'] = None; response['diagnostics'] = [{'reason': 'additional_contacts', 'relation_id': 200, 'node_ids': [99]}]
    if change == 'extra': response['unexpected'] = True
    script = tmp_path / 'worker.py'
    script.write_text('import json,sys\nsys.stdin.read()\n' + f'print(json.dumps({response!r}))\n')
    dataset = terminals.dataset(); graph = build_graph(dataset, 'Q1'); main, _, path = select_main_path(graph)
    with pytest.raises(ValueError, match='Rust-Graph'):
        terminal_context_rust(dataset, graph, main, path, waterway_relation_index(dataset),
                              command=[sys.executable, str(script)])


@pytest.mark.parametrize('change', ['schema', 'path', 'negative', 'order', 'missing', 'exit'])
def test_bad_worker_positions_are_errors_without_fallback(change, tmp_path):
    output = {'schema_version': 1, 'path_node_ids': [1, 2, 3], 'distances_m': [0., 1., 2.]}
    if change == 'schema': output['schema_version'] = True
    if change == 'path': output['path_node_ids'] = [1, 3, 2]
    if change == 'negative': output['distances_m'] = [0., -1., 2.]
    if change == 'order': output['distances_m'] = [0., 2., 1.]
    if change == 'missing': output['distances_m'] = [0., 1.]
    script = tmp_path / 'worker.py'
    script.write_text('import json,sys\nsys.stdin.read()\n' +
                      ('sys.exit(2)\n' if change == 'exit' else f'print(json.dumps({output!r}))\n'))
    graph = nx.Graph(); graph.add_edge(1, 2, length_m=1.); graph.add_edge(2, 3, length_m=1.)
    with pytest.raises(ValueError, match='Rust-Graph'):
        stem_positions(graph, [1, 2, 3], None, backend='rust', rust_command=[sys.executable, str(script)])


def test_native_stem_cannot_overwrite_reference(tmp_path):
    target = tmp_path / 'reference.json'; target.write_text('keep')
    with pytest.raises(SystemExit):
        reference.main(['--record', str(target), '--stem-backend', 'rust', '--rust-command', 'worker'])
    assert target.read_text() == 'keep'
