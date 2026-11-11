"""Exact Way/relation projection, boundary ties and full-model migration proof."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess

import pytest

from native_pbf_helpers import read_pbf_graph_rust
from riverfahrplan import passages, structure_events, structure_relations
from riverfahrplan.model import RiverEvent, RiverPassage
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation

spec = importlib.util.spec_from_file_location('structure_fixtures', Path(__file__).with_name('test_graph_rust.py'))
fixtures = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference


def synthetic():
    data = OsmDataset()
    for id, lon, lat in [(1, 10., 50.), (2, 10., 50.01), (3, 10., 50.02), (4, 10., 50.03),
                         (10, 9.99, 50.005), (11, 10.01, 50.005),
                         (12, 9.99, 50.025), (13, 10.01, 50.025),
                         (14, 9.99, 50.015), (15, 10.01, 50.015)]:
        data.nodes[id] = OsmNode(id, lon, lat, {})
    data.ways[100] = OsmWay(100, [4, 3, 2, 1], {'waterway': 'river', 'wikidata': 'QTEST', 'name': 'Testfluss'})
    data.ways[500] = OsmWay(500, [10, 11], {'waterway': 'dam', 'name': 'Abschlussdamm 🦦'})
    data.ways[502] = OsmWay(502, [3, 2, 3], {'barrier': 'weir', 'name': 'Wehr'})
    data.ways[501] = OsmWay(501, [14, 15], {'waterway': 'dam'})
    data.ways[600] = OsmWay(600, [10, 12, 13, 11, 10], {'natural': 'water', 'water': 'reservoir', 'name': 'See'})
    data.relations[800] = OsmRelation(800, {'waterway': 'security_lock', 'name': 'Bauwerk'}, [{'type': 'way', 'ref': 501}])
    water = RiverPassage('way', 600, 'reservoir', 'See', 2, 3, 1., 2., matched_node_ids=[2, 3])
    return data, [1, 2, 3, 4], {1: 0., 2: 1000., 3: 2000., 4: 3000.}, {}, [water]


@pytest.mark.parametrize('change', ['base', 'node_suppression', 'different_node_kind', 'relation_suppression',
                                   'member_replacement', 'all_member_roles', 'duplicate_members', 'direct_node',
                                   'missing_way', 'missing_node', 'missing_stem', 'unrelated_relation',
                                   'shared_and_geometric', 'endpoint_touch', 'parallel', 'no_passages',
                                   'upstream_dam', 'waterbody_relation', 'waterbody_missing_relation',
                                   'empty_path', 'way_id_equals_relation_id', 'reverse_path'])
@pytest.mark.parametrize('relations_only', [False, True])
def test_projection_contract(change, relations_only, worker):
    data, path, distances, node_events, water = synthetic()
    if change == 'node_suppression': node_events[2] = RiverEvent(2, 1., 'weir', '')
    if change == 'different_node_kind': node_events[2] = RiverEvent(2, 1., 'dam', '')
    if change == 'relation_suppression':
        data.relations[800].members.append({'type': 'node', 'ref': 2})
        node_events[2] = RiverEvent(2, 1., 'weir', '')
    if change in {'member_replacement', 'all_member_roles', 'shared_and_geometric'}:
        data.relations[800].members.append({'type': 'way', 'ref': 502, 'role': 'outer'})
    if change == 'all_member_roles':
        data.relations[800].members += [{'type': 'way', 'ref': 502, 'role': role} for role in ['inner', '', 'other']]
    if change == 'duplicate_members': data.relations[800].members *= 2
    if change == 'direct_node': data.relations[800].members = [{'type': 'node', 'ref': 3}]
    if change == 'missing_way': data.relations[800].members = [{'type': 'way', 'ref': 999}]
    if change == 'missing_node': del data.nodes[14]
    if change == 'missing_stem': del data.nodes[2]; water = []
    if change == 'unrelated_relation': data.relations[800].tags = {'type': 'waterway', 'waterway': 'river'}
    if change == 'endpoint_touch': data.nodes[14].lat = data.nodes[15].lat = 50.
    if change == 'parallel': data.nodes[14].lon = data.nodes[15].lon = 10.01
    if change == 'no_passages': water = []
    if change == 'upstream_dam': data.ways[500].node_ids = [12, 13]
    if change == 'waterbody_relation':
        data.relations[900] = OsmRelation(900, {'type': 'multipolygon', 'natural': 'water'}, [{'type': 'way', 'ref': 600}])
        water[0].object_type = 'relation'; water[0].osm_id = 900
    if change == 'waterbody_missing_relation': water[0].object_type = 'relation'; water[0].osm_id = 999
    if change == 'empty_path': path = []; water = []
    if change == 'way_id_equals_relation_id':
        data.relations[500] = OsmRelation(500, {'waterway': 'weir'}, [{'type': 'node', 'ref': 4}])
    if change == 'reverse_path': path.reverse(); distances = {n: 3000.-d for n, d in distances.items()}
    function = passages.project_structure_relation_events_python if relations_only else passages.project_way_events_python
    args = (data, path, distances, node_events) if relations_only else (data, path, distances, node_events, water)
    expected = function(*args)
    for backend in ['rust', 'compare']:
        actual = structure_events.project_events(data, path, distances, node_events, water,
                    relations_only=relations_only, backend=backend, rust_command=worker)
        assert actual == expected
    if change == 'base' and not relations_only:
        assert [(e.object_type, e.osm_id) for e in expected] == [('way', 500), ('way', 502), ('relation', 800)]
        assert expected[0].match_method == 'waterbody_boundary'
        assert expected[0].matched_node_ids == [10, 11]
    if change == 'member_replacement' and not relations_only:
        assert all(e.osm_id != 502 for e in expected)


@pytest.mark.parametrize('tags,way_kind,relation_kind', [
    ({}, None, None), ({'waterway': 'dam'}, 'dam', 'dam'), ({'barrier': 'weir'}, 'weir', 'weir'),
    ({'waterway': 'security_lock'}, None, 'weir'), ({'barrier': 'security_lock'}, None, None),
    ({'waterway': 'weir', 'barrier': 'dam'}, 'weir', 'weir'),
    ({'waterway': 'dam', 'barrier': 'weir'}, 'dam', 'dam'),
    ({'waterway': 'security_lock', 'barrier': 'dam'}, 'dam', 'weir'),
    ({'waterway': 'stream', 'barrier': 'dam'}, 'dam', 'dam'),
    ({'waterway': 'DAM'}, None, None),
])
def test_ordered_shared_classification_rules(tags, way_kind, relation_kind, worker):
    data, path, distances, nodes, water = synthetic()
    data.ways[502].tags = tags
    data.relations[800].tags = tags
    expected = passages.project_way_events_python(data, path, distances, nodes, water)
    actual = passages.project_way_events(data, path, distances, nodes, water, backend='compare', rust_command=worker)
    assert actual == expected
    assert next((e.kind for e in actual if e.osm_id == 502), None) == way_kind
    assert next((e.kind for e in actual if e.osm_id == 800), None) == relation_kind


@pytest.mark.parametrize('tie', ['span', 'object_type', 'id', 'first_passage', 'downstream_equal', 'shared_node_ids'])
def test_boundary_selection_ties(tie, worker):
    data, path, distances, nodes, water = synthetic()
    second = copy.deepcopy(water[0]); second.osm_id = 601
    data.ways[601] = OsmWay(601, list(data.ways[600].node_ids), {})
    if tie == 'span': second.upstream_km = 1.5
    if tie == 'object_type':
        second.object_type = 'relation'
        data.relations[601] = OsmRelation(601, {}, [{'type': 'way', 'ref': 600}])
    if tie == 'id': second.osm_id = 599; data.ways[599] = OsmWay(599, list(data.ways[600].node_ids), {})
    if tie == 'first_passage': second.osm_id = 600; second.downstream_km = 3.; second.upstream_km = 4.
    if tie == 'downstream_equal':
        data.nodes[10].lat = data.nodes[11].lat = 50.015
        # Identical coordinates guarantee a true distance tie at both ends.
        data.nodes[3].lat = data.nodes[2].lat
    if tie == 'shared_node_ids': data.ways[500].node_ids = [11, 10, 11, 10]
    water.insert(0, second)
    assert passages.project_way_events(data, path, distances, nodes, water, backend='compare', rust_command=worker) == passages.project_way_events_python(data, path, distances, nodes, water)


def test_reproducible_boundary_geometry_and_large_ids(worker):
    rng = random.Random(271)
    data, path, distances, nodes, water = synthetic()
    for i in range(100):
        base = 2**53 + i*10
        lon, lat = rng.uniform(-170, 170), rng.uniform(-80, 80)
        for id, x, y in [(base, lon-.001, lat), (base+1, lon+.001, lat),
                         (base+2, lon, lat+rng.uniform(-.01, .01)), (base+3, lon, lat+rng.uniform(-.01, .01))]:
            data.nodes[id] = OsmNode(id, x, y, {})
        data.ways[base] = OsmWay(base, [base, base+1], {'waterway': 'dam'})
        data.ways[base+1] = OsmWay(base+1, [base, base+1], {})
        water.append(RiverPassage('way', base+1, 'water', None, base+2, base+3, 0.1+i, 0.9+i))
    assert passages.project_way_events(data, path, distances, nodes, water, backend='compare', rust_command=worker) == passages.project_way_events_python(data, path, distances, nodes, water)


def test_shared_rules_extended_without_rust_source_changes(monkeypatch, worker):
    monkeypatch.setattr(structure_relations, 'WAY_EVENT_RULES', structure_relations.WAY_EVENT_RULES + (('custom', 'test', 'dam'),))
    monkeypatch.setattr(passages, 'WAY_EVENT_RULES', structure_relations.WAY_EVENT_RULES)
    monkeypatch.setattr(structure_events, 'WAY_EVENT_RULES', structure_relations.WAY_EVENT_RULES)
    data, path, distances, nodes, water = synthetic(); data.ways[502].tags = {'custom': 'test'}
    actual = passages.project_way_events(data, path, distances, nodes, water, backend='compare', rust_command=worker)
    assert next(e for e in actual if e.osm_id == 502).kind == 'dam'


def test_native_projection_does_not_call_reference(monkeypatch, worker):
    data, path, distances, nodes, water = synthetic()
    expected = passages.project_way_events_python(data, path, distances, nodes, water)
    def blocked(*a, **kw): raise AssertionError('Python projection called')
    for name in ['project_way_events_python', 'project_structure_relation_events_python', '_way_point_event',
                 '_main_hits', '_dam_waterbody_boundary_match', '_distance_squared', '_intersection']:
        monkeypatch.setattr(passages, name, blocked)
    assert passages.project_way_events(data, path, distances, nodes, water, backend='rust', rust_command=worker) == expected


@pytest.mark.parametrize('name,filename,river_id,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_complete_model_references(name, filename, river_id, old, backend, worker):
    data = reference.load_case(filename, old)
    if name == 'equal_paths': del data.ways[13]
    actual = reference.snapshot(data, river_id, backend=backend, path_backend=backend, stem_backend=backend,
                               events_backend=backend, projection_backend=backend, crossings_backend=backend,
                               structure_backend=backend, rust_command=worker)
    frozen = json.loads((fixtures.ROOT / 'tests/fixtures/graph_reference.json').read_text())
    assert reference.differences(frozen['cases'][name]['output'], actual) == []


def test_actual_pbf_including_waterbody_and_structure(tmp_path, worker, osmium):
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    from riverfahrplan.hydrology import build_river_model
    data, _, _, _, _ = synthetic()
    elements = [{'type': 'node', 'id': n.osm_id, 'lon': n.lon, 'lat': n.lat} for n in data.nodes.values()]
    elements += [{'type': 'way', 'id': w.osm_id, 'nodes': w.node_ids, 'tags': w.tags} for w in data.ways.values()]
    elements += [{'type': 'relation', 'id': r.osm_id, 'members': r.members, 'tags': r.tags} for r in data.relations.values()]
    pbf = tmp_path / 'structures.pbf'; fixtures.pbf_fixtures.make_pbf({'elements': elements}, pbf, osmium)
    loaded = load_pbf_dataset(pbf, osmium_command=osmium, expressions=REGIONAL_FILTER_EXPRESSIONS)
    python_graph = fixtures.build_graph(loaded, 'QTEST')
    native_graph = read_pbf_graph_rust([pbf], 'QTEST', command=worker, osmium_command=osmium)
    fixtures.assert_graph_equivalent(python_graph, native_graph)
    expected = build_river_model(loaded, python_graph, 'QTEST')
    actual = build_river_model(loaded, native_graph, 'QTEST', path_backend='compare', stem_backend='compare',
                              events_backend='compare', projection_backend='compare', crossings_backend='compare',
                              structure_backend='compare', rust_command=worker)
    assert actual.as_dict() == expected.as_dict()
    dam = next(e for e in actual.events if e.osm_id == 500)
    assert dam.match_method == 'waterbody_boundary'
    assert dam.boundary_osm_id == 600
    assert any(e.osm_id == 800 and e.object_type == 'relation' for e in actual.events)


def test_python_default_and_invalid_backend():
    data, path, distances, nodes, water = synthetic()
    assert passages.project_way_events(data, path, distances, nodes, water, rust_command='missing') == passages.project_way_events_python(data, path, distances, nodes, water)
    with pytest.raises(ValueError, match='backend'):
        passages.project_way_events(data, path, distances, nodes, water, backend='invalid')


@pytest.mark.parametrize('change', ['version', 'unknown_field', 'duplicate_way', 'duplicate_relation',
                                   'missing_segment_node', 'invalid_rule', 'duplicate_path', 'invalid_passage'])
def test_worker_rejects_invalid_requests(change, worker, monkeypatch):
    data, path, distances, nodes, water = synthetic()
    captured = []
    def capture(command, mode, payload, timeout, **kw): captured.append(copy.deepcopy(payload)); return []
    monkeypatch.setattr(structure_events, '_run', capture)
    passages.project_way_events(data, path, distances, nodes, water, backend='rust', rust_command=worker)
    payload = captured[0]
    if change == 'version': payload['schema_version'] = 1
    if change == 'unknown_field': payload['unknown'] = 0
    if change == 'duplicate_way': payload['ways'].append(payload['ways'][0])
    if change == 'duplicate_relation': payload['relations'].append(payload['relations'][0])
    if change == 'missing_segment_node': payload['nodes'] = [n for n in payload['nodes'] if n['id'] != 1]
    if change == 'invalid_rule': payload['way_rules'] = [['waterway', 'dam', '']]
    if change == 'duplicate_path': payload['path'].append(payload['path'][0])
    if change == 'invalid_passage': payload['passages'][0]['object_type'] = 'node'
    completed = subprocess.run([worker, '--structure-events'], input=json.dumps(payload), text=True, capture_output=True)
    assert completed.returncode != 0 and not completed.stdout and completed.stderr


@pytest.mark.parametrize('change', ['schema', 'id', 'duplicate', 'order', 'label', 'kind', 'nonfinite',
                                   'range', 'midpoint', 'hits', 'boundary_id', 'boundary_type', 'extra'])
def test_adapter_rejects_corrupt_events(change, monkeypatch):
    from dataclasses import asdict
    data, path, distances, nodes, water = synthetic()
    items = [{k: v for k, v in asdict(e).items() if k in {'osm_id', 'object_type', 'km', 'kind', 'label',
              'match_method', 'matched_node_ids', 'matched_km_range', 'boundary_object_type', 'boundary_osm_id'}}
             for e in passages.project_way_events_python(data, path, distances, nodes, water)]
    payload = {'schema_version': 1, 'events': items}
    if change == 'schema': payload['schema_version'] = True
    if change == 'id': items[0]['osm_id'] = True
    if change == 'duplicate': items.append(items[0])
    if change == 'order': items.reverse()
    if change == 'label': items[0]['label'] = 'wrong'
    if change == 'kind': items[0]['kind'] = 'weir'
    if change == 'nonfinite': items[0]['km'] = float('nan')
    if change == 'range': items[0]['matched_km_range'] = [2., 1.]
    if change == 'midpoint': items[1]['km'] += 1.
    if change == 'hits': items[1]['matched_node_ids'].reverse()
    if change == 'boundary_id': items[0]['boundary_osm_id'] = 999
    if change == 'boundary_type': items[0]['boundary_object_type'] = 'node'
    if change == 'extra': items[0]['unexpected'] = True
    def run(*a, decoder=None, **kw): return decoder(payload)
    monkeypatch.setattr(structure_events, '_run', run)
    with pytest.raises(ValueError):
        passages.project_way_events(data, path, distances, nodes, water, backend='rust', rust_command='mock')
