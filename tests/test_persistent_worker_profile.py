"""Repeat real model lifecycles in one process and compare fresh-worker hashes."""
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import ROOT, module, reference, worker

helper = module('persistent_worker_diagnostic', ROOT/'scripts/diagnose-side-routes.py')


def test_repeated_models_release_store_without_closing_shared_worker(worker, tmp_path):
    cases = [('simple_river.json', 'QTEST'),
             ('muehlengraben_terminal_and_lake.json', 'Q89992007')]
    subsets = []
    expected = []
    for number, (filename, identity) in enumerate(cases):
        data = reference.load_case(filename)
        path = tmp_path/f'{number}.json'
        with RustWorkerSession(worker) as session:
            session.import_dataset('data', data)
            session.dataset_subset_file('data', path, node_ids=data.nodes,
                                        way_ids=data.ways, relation_ids=data.relations)
        subsets.append((path, identity))
        expected.append(helper.trial(worker, path, identity, True, 256*1024**2, 300))
    with RustWorkerSession(worker, cache_limit_bytes=256*1024**2) as session:
        pid = session.process.pid
        for _ in range(3):
            for (path, identity), baseline in zip(subsets, expected):
                phases = []
                result = helper.trial(worker, path, identity, True, 256*1024**2,
                                      300, phases=phases, session=session)
                assert result['worker_pid'] == pid
                assert session.process.poll() is None
                for key in ('prefix_sha256', 'side_sha256', 'final_sha256'):
                    assert result[key] == baseline[key]
                for key, value in result['store_after_release'].items():
                    if key.startswith('retained_') and not key.endswith('_limit'):
                        assert value == 0, key
                assert phases[-1]['phase'] == 'release_dataset'
                assert all(p['status'] == 'ok' for p in phases)
    assert session.process.poll() is not None
