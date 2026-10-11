"""Direct point classification, terminal merging and full-model parity."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

from riverfahrplan import feature_specs, path_events
from riverfahrplan.feature_specs import FeatureSpec, FeatureVariant
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode
from riverfahrplan.path_events import main_path_events


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result


fixtures = module('events_graph_fixtures', 'test_graph_rust.py')
features = module('events_feature_fixtures', 'test_feature_pipeline.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium


@pytest.mark.parametrize('name,filename,river_id,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_full_native_comparison_chain_preserves_frozen_models(name, filename, river_id, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == 'equal_paths': del dataset.ways[13]
    before = copy.deepcopy(dataset.to_overpass_json())
    output = reference.snapshot(dataset, river_id, backend=backend, path_backend=backend,
                                stem_backend=backend, events_backend=backend, rust_command=worker)
    baseline = json.loads((fixtures.ROOT / 'tests/fixtures/graph_reference.json').read_text())
    assert reference.differences(baseline['cases'][name]['output'], output) == []
    assert dataset.to_overpass_json() == before


@pytest.mark.parametrize('filename,river_id', [
    ('simple_river.json', 'QTEST'), ('multiway_side_stream.json', 'QTEST'),
    ('multiway_side_stream.json', 'R901'), ('rhumekanal_terminal_connections.json', 'Q141637948'),
    ('muehlengraben_terminal_and_lake.json', 'Q89992007'), ('graph_contract_edges.json', 'R100'),
])
def test_pbf_graph_through_point_events_preserves_full_model(filename, river_id, worker, osmium, tmp_path):
    from riverfahrplan.graph_rust import read_pbf_graph_rust
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    source = fixtures.pbf_fixtures.make_pbf(json.loads((fixtures.ROOT / 'tests/fixtures' / filename).read_text()),
                                            tmp_path / 'input.pbf', osmium)
    dataset = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    graph = read_pbf_graph_rust([source], river_id, command=worker, osmium_command=osmium)
    expected = build_river_model(dataset, build_graph(dataset, river_id), river_id).as_dict()
    actual = build_river_model(dataset, graph, river_id, path_backend='rust', stem_backend='rust',
                               events_backend='rust', rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []


def point_case(tags, distances=None):
    dataset = OsmDataset()
    nodes = [9007199254740993 + i for i in range(len(tags))]
    for node, values in zip(nodes, tags): dataset.nodes[node] = OsmNode(node, 10., 51., values)
    distances = distances if distances is not None else [0., *[i * 123.456789 for i in range(1, len(tags))]]
    return dataset, nodes, dict(zip(nodes, distances))


@pytest.mark.parametrize('tags', [
    {}, {'name': ''}, {'name': 'Große Söse · Wehr 🦦'}, {'waterway': 'weir'},
    {'waterway': 'dam', 'name': 'Mauer'}, {'waterway': 'waterfall'}, {'waterway': 'rapids'},
    {'waterway': 'lock_gate'}, {'waterway': 'sluice_gate'}, {'waterway': 'floodgate'},
    {'waterway': 'fish_pass'}, {'barrier': 'weir'}, {'barrier': 'dam'}, {'natural': 'spring'},
    {'ford': 'no'}, {'ford': ''}, {'man_made': 'mineshaft', 'mineshaft_type': 'air', 'disused': 'yes'},
    {'man_made': 'mineshaft', 'mineshaft_type': 'access'}, {'man_made': 'mineshaft', 'mineshaft_type': 'other'},
    {'waterway': 'weir', 'barrier': 'dam', 'natural': 'spring', 'ford': 'yes', 'name': 'Priorität'},
    {'man_made': 'mineshaft', 'mineshaft_type': 'air', 'ford': 'yes'},
])
def test_every_feature_and_first_matching_rule(tags, worker):
    dataset, path, distances = point_case([{'name': 'Mündung'}, tags, {'name': 'Quelle'}])
    expected = main_path_events(dataset, path, distances)
    for backend in ['rust', 'compare']:
        actual = main_path_events(dataset, path, distances, backend=backend, rust_command=worker)
        assert actual == expected and list(actual) == list(expected)


@pytest.mark.parametrize('tags', [
    [{'waterway': 'weir', 'name': 'Wehr'}],
    [{'natural': 'spring', 'name': 'Quelle'}, {'waterway': 'dam', 'name': 'Damm'}],
    [{}, {'name': 'Eins'}, {'name': 'Zwei'}, {}],
])
def test_terminal_kind_and_insertion_order_at_identical_km(tags, worker):
    dataset, path, distances = point_case(tags, [0.] * len(tags))
    expected = main_path_events(dataset, path, distances)
    actual = main_path_events(dataset, path, distances, backend='rust', rust_command=worker)
    assert list(actual) == list(expected) and actual == expected
    assert actual[path[0]].kind == 'mouth'
    if len(path) > 1: assert actual[path[-1]].kind == 'source'


def test_shared_rule_table_can_be_extended_without_native_code_changes(monkeypatch, worker):
    custom = FeatureSpec('custom', tags=(('test', 'yes'),), present_tags=('detail',), variants=(
        FeatureVariant('first_variant', (('mode', 'special'),)),
        FeatureVariant('second_variant', (('mode', 'special'),)),
    ))
    monkeypatch.setattr(feature_specs, 'POINT_FEATURES', (custom, *feature_specs.POINT_FEATURES))
    dataset, path, distances = point_case([{}, {'test': 'yes', 'detail': '', 'mode': 'special', 'name': 'Neu'},
                                          {'test': 'yes'}, {}])
    actual = main_path_events(dataset, path, distances, backend='compare', rust_command=worker)
    assert actual[path[1]].kind == 'first_variant' and path[2] not in actual


def test_random_tags_and_ties_keep_exact_point_output(worker):
    rng = random.Random(635821)
    options = [('waterway', 'weir'), ('waterway', 'dam'), ('ford', 'no'), ('barrier', 'dam'),
               ('natural', 'spring'), ('man_made', 'mineshaft'), ('mineshaft_type', 'air'),
               ('name', 'Söse 🦦'), ('name', ''), ('disused', 'yes')]
    for _ in range(40):
        tags = [dict(rng.sample(options, rng.randrange(0, 6))) for _ in range(rng.randrange(1, 15))]
        dataset, path, distances = point_case(tags, [0.] * len(tags))
        actual = main_path_events(dataset, path, distances, backend='rust', rust_command=worker)
        expected = main_path_events(dataset, path, distances)
        assert actual == expected and list(actual) == list(expected)


def test_features_full_model_and_source_formation_remain_unchanged(worker):
    graph_tests = module('event_hydrology_fixtures', 'test_graph_hydrology.py')
    dataset = features._feature_dataset()
    graph = build_graph(dataset, 'QTEST')
    expected = build_river_model(dataset, graph, 'QTEST').as_dict()
    actual = build_river_model(dataset, graph, 'QTEST', events_backend='compare', rust_command=worker).as_dict()
    assert reference.differences(expected, actual) == []
    dataset = OsmDataset(); dataset.merge_json(graph_tests._source_formation_data())
    # Follow the existing fixture's identity, including the later formation override.
    river_id = dataset.relations[900].tags['wikidata']
    graph = build_graph(dataset, river_id)
    expected = build_river_model(dataset, graph, river_id).as_dict()
    actual = build_river_model(dataset, graph, river_id, events_backend='compare', rust_command=worker).as_dict()
    assert actual == expected


def test_all_features_from_actual_pbf_keep_names_kinds_and_positions(worker, osmium, tmp_path):
    from riverfahrplan.graph_rust import read_pbf_graph_rust
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    source = fixtures.pbf_fixtures.make_pbf(features._feature_dataset().to_overpass_json(), tmp_path / 'features.pbf', osmium)
    dataset = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    graph = read_pbf_graph_rust([source], 'QTEST', command=worker, osmium_command=osmium)
    expected = build_river_model(dataset, build_graph(dataset, 'QTEST'), 'QTEST').as_dict()
    actual = build_river_model(dataset, graph, 'QTEST', path_backend='rust', stem_backend='rust',
                              events_backend='rust', rust_command=worker).as_dict()
    assert actual == expected
    assert {event['node_id']: event['kind'] for event in actual['events']
            if event['node_id'] in features.EXPECTED_FEATURES} == features.EXPECTED_FEATURES


def test_native_does_not_call_python_classification_or_assignment(monkeypatch, worker):
    dataset, path, distances = point_case([{}, {'waterway': 'weir', 'name': 'Wehr'}, {}])
    expected = main_path_events(dataset, path, distances)
    def forbidden(*args, **kwargs): raise AssertionError('Python classifier called')
    monkeypatch.setattr(path_events, 'main_path_events_python', forbidden)
    monkeypatch.setattr(path_events, 'tagged_event', forbidden)
    monkeypatch.setattr(feature_specs, 'classify_point_feature', forbidden)
    assert main_path_events(dataset, path, distances, backend='rust', rust_command=worker) == expected


@pytest.mark.parametrize('change', ['schema', 'empty', 'duplicate', 'negative', 'start', 'order', 'kind', 'extra'])
def test_invalid_worker_requests_are_visible(change, worker):
    request = {'schema_version': 12, 'nodes': [{'id': 1, 'distance_m': 0., 'tags': {}},
                {'id': 2, 'distance_m': 1., 'tags': {}}], 'feature_specs': []}
    if change == 'schema': request['schema_version'] = 11
    if change == 'empty': request['nodes'] = []
    if change == 'duplicate': request['nodes'][1]['id'] = 1
    if change == 'negative': request['nodes'][1]['distance_m'] = -1.
    if change == 'start': request['nodes'][0]['distance_m'] = 1.
    if change == 'order': request['nodes'].append({'id': 3, 'distance_m': .5, 'tags': {}})
    if change == 'kind': request['feature_specs'] = [{'kind': '', 'tags': [], 'present_tags': [], 'variants': []}]
    if change == 'extra': request['unexpected'] = True
    output = subprocess.run([worker, '--path-events'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert output.returncode == 1 and output.stdout == '' and output.stderr


@pytest.mark.parametrize('change', ['schema', 'missing', 'order', 'duplicate', 'id', 'km', 'kind', 'label', 'exit'])
def test_damaged_responses_are_errors_without_fallback(change, tmp_path):
    output = {'schema_version': 1, 'events': [
        {'node_id': 1, 'km': 0., 'kind': 'mouth', 'label': ''},
        {'node_id': 3, 'km': 2., 'kind': 'source', 'label': ''},
        {'node_id': 2, 'km': 1., 'kind': 'weir', 'label': ''}]}
    if change == 'schema': output['schema_version'] = True
    if change == 'missing': del output['events'][1]
    if change == 'order': output['events'].reverse()
    if change == 'duplicate': output['events'].append(output['events'][2])
    if change == 'id': output['events'][2]['node_id'] = True
    if change == 'km': output['events'][2]['km'] = .5
    if change == 'kind': output['events'][0]['kind'] = 'weir'
    if change == 'label': output['events'][2]['label'] = 'waterway=weir'
    script = tmp_path / 'worker.py'
    script.write_text('import json,sys\nsys.stdin.read()\n' +
                      ('sys.exit(2)\n' if change == 'exit' else f'print(json.dumps({output!r}))\n'))
    dataset = OsmDataset()
    for node, tags in [(1, {}), (2, {'waterway': 'weir'}), (3, {})]: dataset.nodes[node] = OsmNode(node, 10., 51., tags)
    with pytest.raises(ValueError, match='Rust-Graph'):
        main_path_events(dataset, [1, 2, 3], {1: 0., 2: 1000., 3: 2000.},
                         backend='rust', rust_command=[sys.executable, str(script)])


def test_native_event_backend_cannot_replace_reference(tmp_path):
    target = tmp_path / 'reference.json'; target.write_text('keep')
    with pytest.raises(SystemExit):
        reference.main(['--record', str(target), '--events-backend', 'rust', '--rust-command', 'worker'])
    assert target.read_text() == 'keep'
