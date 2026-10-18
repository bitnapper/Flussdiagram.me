"""Dependency closure preserves GeoJSON while omitting unrelated geometry."""
import json
import pytest
from riverfahrplan import geojson
from riverfahrplan.geojson_geometry_subset import geometry_request
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_river_geojson_rust import prepared
from test_retained_model_geojson import retained


def roots(nodes=(), ways=(), relations=()):
    return {'schema_version': 93, 'river_id': 'Q1', 'node_ids': list(nodes),
            'way_ids': list(ways), 'relation_ids': list(relations)}


@pytest.mark.parametrize('extra_root', [False, True])
def test_relation_cycles_aliases_and_per_root_seen_sets(extra_root):
    dataset, _ = prepared('base')
    dataset.relations = {
        20: OsmRelation(100, {}, [{'type': 'relation', 'ref': 21}, {'type': 'relation', 'ref': 22}, {'type': 'way', 'ref': 10}]),
        21: OsmRelation(200, {}, [{'type': 'way', 'ref': 11}, {'type': 'relation', 'ref': 20}]),
        22: OsmRelation(200, {}, [{'type': 'way', 'ref': 12}]),
    }
    request = geometry_request(dataset, roots(relations=[20, 22] if extra_root else [20]), 'Q1')
    assert [w['key'] for w in request['ways']] == ([10, 11, 12] if extra_root else [10, 11])
    assert request['relations'] == geometry_request(dataset)['relations']
    assert [r['id'] for r in request['relations']] == [100, 200, 200]


def test_missing_dependencies_are_not_fabricated():
    dataset, _ = prepared('base'); dataset.ways[10].node_ids = [1, 999, 2]
    request = geometry_request(dataset, roots(nodes=[888], ways=[10, 777], relations=[666]), 'Q1')
    assert [w['key'] for w in request['ways']] == [10]
    assert request['ways'][0]['nodes'] == [1, 999, 2]
    assert [n['key'] for n in request['nodes']] == [1, 2]


@pytest.mark.parametrize('change', [
    {'schema_version': True}, {'schema_version': 92}, {'river_id': 'OTHER'}, {'extra': []},
    {'node_ids': None}, {'way_ids': [True]}, {'way_ids': [1.5]}, {'way_ids': [2, 1]},
    {'relation_ids': [1, 1]}, {'node_ids': [2**63]}, {'node_ids': [-(2**63)-1]},
])
def test_invalid_roots_are_rejected(change):
    dataset, _ = prepared('base')
    with pytest.raises(ValueError, match='geometry root'):
        geometry_request(dataset, {**roots(), **change}, 'Q1')


@pytest.mark.parametrize('invalid', ['coordinate', 'way_nodes', 'tag'])
def test_unused_geometry_does_not_hide_invalid_input(invalid):
    dataset, _ = prepared('base')
    dataset.nodes[999] = OsmNode(999, 1., 1.)
    dataset.ways[999] = OsmWay(999, [999], {})
    if invalid == 'coordinate': dataset.nodes[999].lon = float('nan')
    if invalid == 'way_nodes': dataset.ways[999].node_ids = ['invalid']
    if invalid == 'tag': dataset.ways[999].tags['water'] = float('nan')
    with pytest.raises(ValueError): geometry_request(dataset, roots(nodes=[1, 2, 3]), 'Q1')


def test_unrelated_geometry_is_omitted_but_all_main_relation_identities_remain(worker, tmp_path):
    dataset, model = prepared('nested')
    for ident in range(1000, 5000): dataset.nodes[ident] = OsmNode(ident, ident/1000, 20.)
    for ident in range(1000, 1500): dataset.ways[ident] = OsmWay(ident, [ident, ident+1], {})
    dataset.relations[9999] = OsmRelation(12345, {'type': 'waterway', 'wikidata': 'Q1'},
        [{'type': 'way', 'ref': ident} for ident in range(1000, 1500)])
    expected = geojson.river_geojson(model, dataset)
    assert 12345 in expected['features'][0]['properties']['osm_relation_ids']
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        request = geometry_request(dataset, s.model_geojson_roots('held', 'Q1'), 'Q1')
        full = geometry_request(dataset)
        assert len(request['nodes']) <= 6 and len(request['ways']) <= 3
        assert request['relations'] == full['relations']
        assert len(json.dumps(request)) < len(json.dumps(full))/4
        assert geojson.river_geojson(model, dataset, backend='compare', rust_command=s,
            retained_model_key='held') == expected
        target = tmp_path/'river.geojson'
        geojson.write_river_geojson(model, dataset, target, backend='compare', rust_command=s,
            retained_model_key='held')
        assert json.loads(target.read_bytes()) == expected and s.stats() == before


def test_reachable_invalid_reference_still_fails_without_replacing_artifact(worker, tmp_path):
    dataset, model = prepared('nested')
    dataset.relations[21].members.append({'type': 'unknown', 'ref': 'invalid'})
    target = tmp_path/'river.geojson'; target.write_bytes(b'keep original')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        with pytest.raises(ValueError, match='reference'):
            geojson.write_river_geojson(model, dataset, target, backend='rust', rust_command=s, retained_model_key='held')
        assert target.read_bytes() == b'keep original'
        assert not list(tmp_path.glob('.riverfahrplan-*')) and s.stats() == before


def test_root_protocol_errors_preserve_caller_owned_handles(worker):
    _, model = prepared('side')
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); s.put('caller', {'keep': True}); before = s.stats()
        packet = {'op': 'model_geojson_roots', 'schema_version': 93, 'key': 'held', 'river_id': 'Q1'}
        for changes in ({'schema_version': 92}, {'river_id': 'OTHER'}, {'key': 'missing'}, {'key': 'caller'}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before
        plan = s.model_geojson_roots('held', 'Q1')
        assert plan['schema_version'] == 93 and plan['river_id'] == 'Q1'
        assert s.stats() == before and s.get('caller') == {'keep': True}
