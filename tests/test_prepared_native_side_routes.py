"""Prepared side-route lookups preserve complete models and stay river-local."""
from copy import deepcopy

import pytest

from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, reference, module, ROOT

benchmark = module('side_route_preparation_benchmark', ROOT/'scripts/benchmark-side-route-preparation.py')


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_reference_models_match_per_group_routes(name, filename, identity, old, worker):
    data = reference.load_case(filename, old)
    if name == 'equal_paths':
        del data.ways[13]
    with RustWorkerSession(worker) as session:
        session.import_dataset('data', data)
        session.dataset_model_start('data', identity, save_as='prefix')
        for stage in ('features', 'connections', 'transfers'):
            getattr(session, 'dataset_model_'+stage)('data', 'prefix', save_as='prefix')
        original = deepcopy(session.get('prefix'))
        expected = None
        for reuse in (False, True, None):
            session.operation(benchmark.operation(reuse))
            for stage in ('branches', 'finalize'):
                getattr(session, 'dataset_model_'+stage)('data', 'result', save_as='result')
            actual = session.get('result')
            if expected is None:
                expected = actual
            assert actual == expected
            assert session.get('prefix') == original
            session.drop('result')
        session.drop('prefix'); session.drop('data')
        stats = session.stats()
        assert stats['retained_values'] == stats['retained_datasets'] == 0


@pytest.mark.parametrize('groups', [1, 8, 32])
@pytest.mark.parametrize('sum_mode', ['plain', 'compensated'])
def test_many_disjoint_groups_and_repeated_queries(groups, sum_mode, worker):
    with RustWorkerSession(worker) as session:
        session.import_dataset('data', benchmark.dataset(groups))
        session.dataset_model_start('data', 'QMAIN', save_as='prefix')
        session.dataset_model_transfers('data', 'prefix', save_as='prefix')
        source = session.get('prefix')
        expected = None
        for reuse in (False, True, None, True):
            session.operation(benchmark.operation(reuse, sum_mode=sum_mode))
            actual = session.get('result')
            assert len(actual['side_network_branches']) == groups
            if expected is None:
                expected = actual
            assert actual == expected
            assert session.get('prefix') == source
            session.drop('result')
