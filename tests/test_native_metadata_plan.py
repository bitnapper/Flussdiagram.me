"""Availability filtering after role union avoids full OSM ID transfers."""
from copy import deepcopy
import pytest
from flussdiagramme.worker_session import RustWorkerSession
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
