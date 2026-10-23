"""Direct builds reuse model threads across batches with fresh per-river state."""
import json
import os

import pytest

from test_native_river_build import execute, prepare, worker, osmium, pbf_fixtures, data


@pytest.mark.parametrize('workers', [2, 4])
def test_direct_pool_reuses_threads_after_item_errors_and_matches_serial(workers, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    ids = ['QTEST', 'QABSENT', 'QOTHER', 'W200', 'W100200', 'QABSENT2']
    outputs = []
    for count in (1, workers):
        output = tmp_path/f'output-{count}'
        plan = prepare.plan([source], ids, output, osmium_command=osmium,
                            workers=count, batch_size=2)
        result = execute(worker, plan, env={**os.environ, 'RIVERFAHRPLAN_NATIVE_TRACE_MEMORY': '0'})
        assert result.returncode == 2, result.stderr
        report = json.loads(result.stdout)
        assert report['summary'] == dict(requested=6, rendered=4, failed=2)
        assert all(value == 0 for value in report['retained_after'].values())
        outputs.append({str(p.relative_to(output)): p.read_bytes()
                        for p in (output/'rivers').glob('*/river.*')})
        if count == 1:
            continue
        batches = report['batches']
        assert len(batches) == 3
        assert [b['parallel']['threads_started'] for b in batches] == [2, 0, 0]
        assert all(b['parallel']['thread_policy'] == 'reuse_per_build' for b in batches)
        assert all(b['parallel']['pool_threads'] == 2 for b in batches)
        rows = report['rivers']
        assert len({r['parallel']['thread_id'] for r in rows}) == 2
        for slot in range(2):
            assert len({r['parallel']['thread_id'] for r in rows if r['parallel']['slot'] == slot}) == 1
        # A second process reuses completed checkpoints and retries only failures.
        plan['incremental'] = True
        # Keep original target set for cache binding; failed targets are retried.
        plan['river_ids'] = ids
        resumed = execute(worker, plan, env={**os.environ, 'RIVERFAHRPLAN_NATIVE_TRACE_MEMORY': '0'})
        assert resumed.returncode == 2, resumed.stderr
        resumed_report = json.loads(resumed.stdout)
        assert resumed_report['cache']['reused'] == 4
        assert all(value == 0 for value in resumed_report['retained_after'].values())
        assert outputs[-1] == {str(p.relative_to(output)): p.read_bytes()
                               for p in (output/'rivers').glob('*/river.*')}
    assert outputs[0] == outputs[1]
