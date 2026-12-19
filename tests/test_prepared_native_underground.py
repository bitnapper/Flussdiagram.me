"""Prepared native underground topology stays local to one model composition."""
from copy import deepcopy

import pytest

from flussdiagramme.worker_session import RustWorkerSession, model_configuration
from test_graph_rust import worker, reference


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_prepared_and_per_query_composition_preserve_source(name, filename, identity, old, worker):
    dataset = reference.load_case(filename, old)
    if name == 'equal_paths':
        del dataset.ways[13]
    with RustWorkerSession(worker) as session:
        session.import_dataset('data', dataset)
        session.dataset_model_start('data', identity, save_as='prefix')
        for stage in ('features', 'connections', 'transfers', 'side_networks'):
            getattr(session, 'dataset_model_'+stage)('data', 'prefix', save_as='prefix')
        source = deepcopy(session.get('prefix'))
        expected = None
        for key, reuse in (('control', False), ('prepared', True), ('default', None)):
            config = model_configuration('branches', river_id=None, way_river_ids=None)
            if reuse is not None:
                config['reuse_underground'] = reuse
            session.operation({'op':'dataset_model_branches', 'key':'data',
                'model_key':'prefix', 'save_as':key, 'configuration':config})
            actual = session.get(key)
            if expected is None:
                expected = actual
            assert actual == expected
            assert session.get('prefix') == source
            session.drop(key)
        session.drop('prefix')
        session.drop('data')
        stats = session.stats()
        assert stats['retained_values'] == stats['retained_datasets'] == 0
