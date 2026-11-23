"""Ordered native regional selection, retained subsets and index lifecycle."""
from copy import deepcopy
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation
from native_test_api import build_graph
from native_test_api import build_river_model
from riverfahrplan.native_model import _restore
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_subset_preparation import network
from test_bridge_regional import _dataset as bridge_data

def selection(data):
    return {'schema_version': 1, 'node_ids': list(data.nodes), 'way_ids': list(data.ways), 'relation_ids': list(data.relations)}

def test_index_lifecycle_and_failed_requests_are_atomic(worker):
    d = network(3)
    with RustWorkerSession(worker) as s:
        s.import_dataset('region', d)
        before = s.stats()
        with pytest.raises(ValueError, match='not prepared'):
            s.dataset_regional_select('region', 'Q1')
        assert s.stats() == before
        s.dataset_regional_index('region')
        prepared = s.stats()
        selection_before = s.dataset_regional_select('region', 'Q1')
        for dest in ('region', ''):
            with pytest.raises(ValueError):
                s.dataset_regional_subset('region', 'Q1', save_as=dest)
            assert s.stats() == prepared
        s.put('occupied', {'keep': True})
        before = s.stats()
        with pytest.raises(ValueError):
            s.dataset_regional_subset('region', 'Q1', save_as='occupied')
        assert s.stats() == before and s.get('occupied') == {'keep': True}
        s.drop('occupied')
        s.import_dataset('region', d)
        assert s.stats()['retained_regional_indices'] == 0
        with pytest.raises(ValueError, match='not prepared'):
            s.dataset_regional_select('region', 'Q1')
        s.dataset_regional_index('region')
        assert s.dataset_regional_select('region', 'Q1') == selection_before
        s.drop('region')
        assert s.stats()['retained_regional_index_estimated_bytes'] == 0
        assert s.stats()['retained_regional_indices'] == 0
