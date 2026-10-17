"""Availability filtering after role union avoids full OSM ID transfers."""
from copy import deepcopy
import pytest
from riverfahrplan import metadata
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_osm_metadata_rust import example
from test_retained_model_metadata import retained


def relations(dataset):
    return [{'osm_id': r.osm_id, 'wikidata_id': r.tags.get('wikidata')}
            for r in dataset.relations.values()]


@pytest.mark.parametrize('identity', ['Q1', 'R20', 'W10'])
def test_plan_filtered_by_adapter_equals_schema89_for_every_availability_subset(identity, worker):
    dataset, model = example(identity)
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        plan = s.model_metadata_plan('held', identity, {'relations': relations(dataset)})
        assert plan['schema_version'] == 90
        assert any(o['osm_id'] == 999 for o in plan['objects'])
        assert all(o['object_type'] in {'node', 'way', 'relation'} for o in plan['objects'])
        # Removing an object can only remove its record; aggregation of roles commutes.
        for kind in ('node', 'way', 'relation'):
            candidates = getattr(dataset, {'node': 'nodes', 'way': 'ways', 'relation': 'relations'}[kind])
            for key in list(candidates):
                known = {'node': list(dataset.nodes), 'way': list(dataset.ways), 'relation': list(dataset.relations)}
                known[kind].remove(key)
                expected = s.model_metadata('held', identity, {'known_objects': known, 'relations': relations(dataset)})
                filtered = [o for o in plan['objects'] if o['osm_id'] in known[o['object_type']]]
                assert filtered == expected['objects']
        assert s.stats() == before


class NoEnumeration(dict):
    def __iter__(self): raise AssertionError('full OSM ID collection enumerated')
    def keys(self): raise AssertionError('full OSM ID collection enumerated')


def test_held_adapter_does_not_enumerate_nodes_or_ways(worker):
    dataset, model = example()
    expected = metadata.collect_osm_metadata(dataset, model, [10, 10, 999])
    dataset.nodes = NoEnumeration(dataset.nodes); dataset.ways = NoEnumeration(dataset.ways)
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model))
        assert metadata.collect_osm_metadata(dataset, model, None, backend='rust',
            rust_command=s, retained_model_key='held') == expected


@pytest.mark.parametrize('corruption', ['schema', 'bool_schema', 'identity', 'kind', 'bool_id',
    'duplicate_missing', 'order_missing', 'role_missing', 'empty_roles_missing', 'extra_missing'])
def test_all_candidates_are_validated_before_missing_objects_are_filtered(corruption, worker, monkeypatch):
    dataset, model = example()
    row = {'object_type': 'way', 'osm_id': 999, 'roles': ['main']}
    response = {'schema_version': 90, 'objects': [deepcopy(row)]}
    if corruption == 'schema': response['schema_version'] = 1
    if corruption == 'bool_schema': response['schema_version'] = True
    if corruption == 'identity': response['objects'][0]['osm_id'] = '999'
    if corruption == 'kind': response['objects'][0]['object_type'] = 'unknown'
    if corruption == 'bool_id': response['objects'][0]['osm_id'] = True
    if corruption == 'duplicate_missing': response['objects'].append(deepcopy(row))
    if corruption == 'order_missing': response['objects'].append({**row, 'osm_id': 998})
    if corruption == 'role_missing': response['objects'][0]['roles'] = ['invented']
    if corruption == 'empty_roles_missing': response['objects'][0]['roles'] = []
    if corruption == 'extra_missing': response['objects'][0]['extra'] = True
    with RustWorkerSession(worker) as s:
        monkeypatch.setattr(s, 'model_metadata_plan', lambda *a, **kw: response)
        with pytest.raises(ValueError):
            metadata.collect_osm_metadata(dataset, model, None, backend='rust',
                rust_command=s, retained_model_key='held')


def test_missing_candidates_are_valid_and_legacy_protocol_errors_do_not_mutate(worker):
    dataset, model = example()
    with RustWorkerSession(worker) as s:
        s.put('held', retained(model)); before = s.stats()
        packet = {'op': 'model_metadata_plan', 'schema_version': 90, 'key': 'held',
                  'river_id': 'Q1', 'dataset': {'relations': relations(dataset)}}
        for changes in ({'schema_version': 89}, {'river_id': 'QOTHER'}, {'key': 'missing'},
                        {'dataset': {'relations': [], 'known_objects': {}}}):
            with pytest.raises(ValueError): s.operation({**packet, **changes})
            assert s.stats() == before
        assert metadata.collect_osm_metadata(dataset, model, [10, 10, 999], backend='compare',
            rust_command=s, retained_model_key='held')
        assert s.stats() == before
