"""Association, projection arithmetic, tie keys and full-model parity."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys

import networkx as nx
import pytest

from riverfahrplan import network_projection, feature_specs
from riverfahrplan.graph import GraphResult, build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.network_projection import project_network_node_features as project
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result


fixtures = module('projection_graph_fixtures', 'test_graph_rust.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium


def synthetic():
    data = OsmDataset()
    for node, lon, lat in [(1, 10., 51.), (2, 10., 51.01), (3, 10., 51.02), (50, 10.001, 51.005)]:
        data.nodes[node] = OsmNode(node, lon, lat, {'man_made': 'mineshaft', 'mineshaft_type': 'air',
                                                  'disused': 'yes', 'name': 'Luftschacht 🦦'} if node == 50 else {})
    data.ways[10] = OsmWay(10, [3, 2, 1], {'waterway': 'stream', 'wikidata': 'QTEST'})
    data.relations[100] = OsmRelation(100, {'type': 'waterway', 'waterway': 'stream', 'wikidata': 'QTEST'}, [
        {'type': 'way', 'ref': 10}, {'type': 'node', 'ref': 50}])
    graph = nx.Graph(); graph.add_edge(1, 2, length_m=100.); graph.add_edge(2, 3, length_m=100.)
    return data, GraphResult(graph, nx.DiGraph(), {10}, {(1, 2), (2, 3)}), [1, 2, 3], {1: 0., 2: 100., 3: 200.}


@pytest.mark.parametrize('name,filename,river_id,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_full_native_chain_preserves_frozen_model(name, filename, river_id, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == 'equal_paths': del dataset.ways[13]
    output = reference.snapshot(dataset, river_id, backend=backend, path_backend=backend, stem_backend=backend,
                                events_backend=backend, projection_backend=backend, rust_command=worker)
    baseline = json.loads((fixtures.ROOT / 'tests/fixtures/graph_reference.json').read_text())
    assert reference.differences(baseline['cases'][name]['output'], output) == []


@pytest.mark.parametrize('change', ['direct', 'member_way', 'both', 'first_relation', 'duplicate_members',
                                   'missing_node', 'missing_way', 'unrelated', 'assigned', 'no_segments',
                                   'missing_endpoint', 'collapsed', 'zero_length', 'ford_precedence', 'named_only'])
def test_membership_scopes_missing_data_and_provenance(change, worker):
    data, result, path, distances = synthetic()
    if change in {'member_way', 'both', 'first_relation'}:
        data.ways[20] = OsmWay(20, [3, 50, 1], {})
        if change == 'first_relation':
            data.relations[101] = OsmRelation(101, {}, [{'type': 'way', 'ref': 10}, {'type': 'way', 'ref': 20}])
        else:
            if change == 'member_way': data.relations[100].members.pop()
            data.relations[100].members.append({'type': 'way', 'ref': 20})
    if change == 'duplicate_members': data.relations[100].members *= 2
    if change == 'missing_node': del data.nodes[50]
    if change == 'missing_way': data.relations[100].members.append({'type': 'way', 'ref': 999})
    if change == 'unrelated': data.relations[100].members[0]['ref'] = 999
    if change == 'no_segments': del data.nodes[2]
    if change == 'missing_endpoint': del data.nodes[1]
    if change == 'collapsed': data.nodes[2].lon, data.nodes[2].lat = data.nodes[1].lon, data.nodes[1].lat
    if change == 'zero_length': result.graph[1][2]['length_m'] = 0.
    if change == 'ford_precedence': data.nodes[50].tags['ford'] = 'yes'
    if change == 'named_only': data.nodes[50].tags = {'name': 'Nur Name'}
    assigned = {50} if change == 'assigned' else set(path)
    before = copy.deepcopy(data.to_overpass_json())
    expected = project(data, result, path, distances, assigned)
    assert project(data, result, path, distances, assigned, backend='rust', rust_command=worker) == expected
    assert project(data, result, path, distances, assigned, backend='compare', rust_command=worker) == expected
    assert data.to_overpass_json() == before
    if change == 'first_relation': assert expected[0].match_method == 'relation_node_projection'
    if change in {'member_way', 'both'}: assert expected[0].match_method == 'network_node_projection'
    if change == 'ford_precedence': assert expected[0].kind == 'ford'


@pytest.mark.parametrize('point', [(10.1, 50.99), (10.1, 51.03), (10., 51.01), (10.001, 51.005)])
def test_fraction_clamping_and_exact_projection_audit(point, worker):
    data, result, path, distances = synthetic()
    data.nodes[50].lon, data.nodes[50].lat = point
    assert project(data, result, path, distances, set(path), backend='compare', rust_command=worker) == project(data, result, path, distances, set(path))


def test_equal_geometry_uses_node_id_tie_key_not_first_segment(worker):
    data, result, _, _ = synthetic()
    path = [3, 2, 1]
    data.nodes[1].lat = data.nodes[3].lat = 51.
    data.nodes[2].lat = 51.01
    data.nodes[50].lat = 51.005
    distances = {3: 0., 2: 100., 1: 200.}
    expected_audit = []
    network_projection.project_network_node_features_python(data, result, path, distances, set(path), audit=expected_audit)
    assert expected_audit[0]['segment_node_ids'] == [2, 1]
    project(data, result, path, distances, set(path), backend='compare', rust_command=worker)


def test_random_geometry_relations_large_ids_and_segment_decisions(worker):
    rng = random.Random(85203)
    for _ in range(70):
        data, result, path, distances = synthetic()
        for node in data.nodes.values():
            node.lon = rng.uniform(-179., 179.); node.lat = rng.uniform(-89., 89.)
        large = 9007199254740993
        data.nodes[large] = OsmNode(large, rng.uniform(-179., 179.), rng.uniform(-89., 89.),
                                   {'man_made': 'mineshaft', 'mineshaft_type': 'access', 'name': 'Stollen'})
        data.relations[100].members.extend([{'type': 'node', 'ref': large}, {'type': 'node', 'ref': 50}])
        result.graph[1][2]['length_m'] = rng.uniform(0., 100000.)
        result.graph[2][3]['length_m'] = rng.uniform(0., 100000.)
        distances[2] = result.graph[1][2]['length_m']; distances[3] = distances[2] + result.graph[2][3]['length_m']
        expected = project(data, result, path, distances, set(path))
        actual = project(data, result, path, distances, set(path), backend='compare', rust_command=worker)
        assert actual == expected and [e.node_id for e in actual] == [50, large]


def test_relation_order_wins_before_global_node_order(worker):
    data, result, path, distances = synthetic()
    data.nodes[40] = OsmNode(40, 10.001, 51.015, {'man_made': 'mineshaft', 'name': 'Zweiter'})
    data.relations[101] = OsmRelation(101, {}, [{'type': 'way', 'ref': 10}, {'type': 'node', 'ref': 40}])
    actual = project(data, result, path, distances, set(path), backend='compare', rust_command=worker)
    assert [event.node_id for event in actual] == [50, 40]


def test_nearly_equal_projection_decisions_keep_the_reference_tie_key(worker):
    import math
    data, result, path, distances = synthetic()
    data.nodes[1].lat = data.nodes[3].lat = 51.
    for point in [51.005, math.nextafter(51.005, math.inf), math.nextafter(51.005, -math.inf)]:
        data.nodes[50].lat = point
        project(data, result, path, distances, set(path), backend='compare', rust_command=worker)


def test_shared_rule_extension_applies_to_network_gate_and_semantics(monkeypatch, worker):
    from riverfahrplan.feature_specs import FeatureSpec, FeatureVariant, NETWORK_NODE_SCOPE
    custom = FeatureSpec('vent', tags=(('man_made', 'vent'),), scope=NETWORK_NODE_SCOPE,
                         variants=(FeatureVariant('air_vent', (('vent_type', 'air'),)),))
    monkeypatch.setattr(feature_specs, 'POINT_FEATURES', (custom, *feature_specs.POINT_FEATURES))
    data, result, path, distances = synthetic()
    data.nodes[50].tags = {'man_made': 'vent', 'vent_type': 'air', 'name': 'Lüftung'}
    actual = project(data, result, path, distances, set(path), backend='compare', rust_command=worker)
    assert actual[0].kind == 'air_vent' and actual[0].label == 'Lüftung'


@pytest.mark.parametrize('filename,river_id', [
    ('simple_river.json', 'QTEST'), ('multiway_side_stream.json', 'QTEST'),
    ('multiway_side_stream.json', 'R901'), ('rhumekanal_terminal_connections.json', 'Q141637948'),
    ('muehlengraben_terminal_and_lake.json', 'Q89992007'), ('graph_contract_edges.json', 'R100'),
])
def test_existing_pbf_chain_including_projection_matches_python(filename, river_id, worker, osmium, tmp_path):
    from riverfahrplan.graph_rust import read_pbf_graph_rust
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    source = fixtures.pbf_fixtures.make_pbf(json.loads((fixtures.ROOT / 'tests/fixtures' / filename).read_text()),
                                          tmp_path / 'input.pbf', osmium)
    data = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    graph = read_pbf_graph_rust([source], river_id, command=worker, osmium_command=osmium)
    expected = build_river_model(data, build_graph(data, river_id), river_id).as_dict()
    actual = build_river_model(data, graph, river_id, path_backend='rust', stem_backend='rust', events_backend='rust',
                               projection_backend='rust', rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []


@pytest.mark.parametrize('member_way', [False, True])
def test_off_path_air_shaft_full_pbf_model(member_way, worker, osmium, tmp_path):
    from riverfahrplan.graph_rust import read_pbf_graph_rust
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    dataset = reference.load_case('simple_river.json')
    dataset.nodes[50] = OsmNode(50, 10.001, 50.015, {'man_made': 'mineshaft', 'mineshaft_type': 'air', 'disused': 'yes'})
    if member_way:
        dataset.ways[150] = OsmWay(150, [3, 50, 1], {'waterway': 'stream', 'name': 'Seitenlauf'})
        dataset.relations[900].members.append({'type': 'way', 'ref': 150, 'role': 'side_stream'})
    else:
        dataset.relations[900].members.append({'type': 'node', 'ref': 50, 'role': 'air_shaft'})
    source = fixtures.pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / 'shaft.pbf', osmium)
    data = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    graph = read_pbf_graph_rust([source], 'QTEST', command=worker, osmium_command=osmium)
    expected = build_river_model(data, build_graph(data, 'QTEST'), 'QTEST').as_dict()
    actual = build_river_model(data, graph, 'QTEST', path_backend='rust', stem_backend='rust', events_backend='rust',
                               projection_backend='compare', rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []
    shaft = next(e for e in actual['events'] if e['osm_id'] == 50)
    assert shaft['kind'] == 'air_shaft'
    assert shaft['match_method'] == ('network_node_projection' if member_way else 'relation_node_projection')


def test_native_association_and_projection_do_not_call_python(monkeypatch, worker):
    data, result, path, distances = synthetic()
    expected = project(data, result, path, distances, set(path))
    def forbidden(*args, **kwargs): raise AssertionError('Python projection called')
    monkeypatch.setattr(network_projection, 'project_network_node_features_python', forbidden)
    monkeypatch.setattr(network_projection, 'tagged_event', forbidden)
    monkeypatch.setattr(network_projection, 'classify_network_node_feature', forbidden)
    monkeypatch.setattr(feature_specs, 'classify_point_feature', forbidden)
    assert project(data, result, path, distances, set(path), backend='rust', rust_command=worker) == expected


@pytest.mark.parametrize('change', ['schema', 'node', 'way', 'relation', 'segment', 'length', 'kind', 'extra'])
def test_bad_native_requests_are_visible(change, monkeypatch, worker):
    data, result, path, distances = synthetic(); requests = []
    original = network_projection._run
    def capture(command, mode, request, *args, **kwargs):
        requests.append(copy.deepcopy(request)); return original(command, mode, request, *args, **kwargs)
    monkeypatch.setattr(network_projection, '_run', capture)
    project(data, result, path, distances, set(path), backend='rust', rust_command=worker)
    request = requests[0]
    if change == 'schema': request['schema_version'] = 12
    if change == 'node': request['nodes'].append(request['nodes'][0])
    if change == 'way': request['ways'].append(request['ways'][0])
    if change == 'relation': request['relations'].append(request['relations'][0])
    if change == 'segment': request['segments'][0]['nodes'] = [1, 99]
    if change == 'length': request['segments'][0]['length_m'] = -1.
    if change == 'kind': request['network_feature_specs'][0]['kind'] = ''
    if change == 'extra': request['unexpected'] = True
    output = subprocess.run([worker, '--network-projection'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert output.returncode == 1 and output.stdout == '' and output.stderr


@pytest.mark.parametrize('change', ['schema', 'assigned', 'duplicate', 'segment', 'fraction', 'km', 'method', 'label', 'exit'])
def test_damaged_responses_fail_without_fallback(change, tmp_path):
    response = {'schema_version': 1, 'events': [{'node_id': 50, 'km': .05, 'kind': 'air_shaft',
        'label': 'Luftschacht 🦦', 'match_method': 'relation_node_projection',
        'segment_node_ids': [1, 2], 'fraction': .5, 'offset_squared': .0001}]}
    if change == 'schema': response['schema_version'] = True
    if change == 'assigned': response['events'][0]['node_id'] = 1
    if change == 'duplicate': response['events'].append(response['events'][0])
    if change == 'segment': response['events'][0]['segment_node_ids'] = [1, 3]
    if change == 'fraction': response['events'][0]['fraction'] = 1.5
    if change == 'km': response['events'][0]['km'] = .03
    if change == 'method': response['events'][0]['match_method'] = 'network_node_projection'
    if change == 'label': response['events'][0]['label'] = 'man_made=mineshaft'
    script = tmp_path / 'worker.py'
    script.write_text('import json,sys\nsys.stdin.read()\n' + ('sys.exit(2)\n' if change == 'exit' else f'print(json.dumps({response!r}))\n'))
    data, result, path, distances = synthetic()
    with pytest.raises(ValueError, match='Rust-Graph'):
        project(data, result, path, distances, set(path), backend='rust', rust_command=[sys.executable, str(script)])


def test_native_projection_cannot_replace_reference(tmp_path):
    target = tmp_path / 'reference.json'; target.write_text('keep')
    with pytest.raises(SystemExit):
        reference.main(['--record', str(target), '--projection-backend', 'rust', '--rust-command', 'worker'])
    assert target.read_text() == 'keep'
