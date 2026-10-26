"""Real worker phase profiles retain model parity and release the measured Store."""
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import ROOT, module, reference, worker

helper = module('feature_memory_diagnostic', ROOT/'scripts/diagnose-side-routes.py')


@pytest.mark.parametrize('filename,identity', [
    ('simple_river.json', 'QTEST'),
    ('multiway_side_stream.json', 'QTEST'),
    ('muehlengraben_terminal_and_lake.json', 'Q89992007'),
])
def test_profile_release_leaves_no_retained_models_or_datasets(filename, identity, worker, tmp_path):
    data = reference.load_case(filename)
    path = tmp_path/'subset.json'
    with RustWorkerSession(worker) as session:
        session.import_dataset('data', data)
        session.dataset_subset_file('data', path, node_ids=data.nodes,
                                    way_ids=data.ways, relation_ids=data.relations)
    phases = []
    profiled = helper.trial(worker, path, identity, True, 256*1024**2, 300, phases=phases)
    plain = helper.trial(worker, path, identity, True, 256*1024**2, 300)
    for key in ('prefix_sha256', 'side_sha256', 'final_sha256'):
        assert profiled[key] == plain[key]
    assert profiled['store_after_release']['retained_values'] == 0
    assert profiled['store_after_release']['retained_datasets'] == 0
    assert all(phase['status'] == 'ok' for phase in phases)
    assert [phase['phase'] for phase in phases][-2:] == ['release_model', 'release_dataset']
