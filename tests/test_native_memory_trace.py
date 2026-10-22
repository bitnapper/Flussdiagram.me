"""Optional diagnostics identify batch lifetimes without changing publication."""
import json
import os

import pytest

from test_native_river_build import execute, prepare, worker, osmium, pbf_fixtures, data


@pytest.mark.parametrize('workers', [1, 2])
def test_memory_trace_preserves_outputs_and_reports_release(workers, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    outputs = []
    for enabled in (False, True):
        output = tmp_path/str(enabled)
        plan = prepare.plan([source], ['QTEST', 'QABSENT', 'QOTHER'], output,
                            osmium_command=osmium, workers=workers, batch_size=4)
        result = execute(worker, plan, env={**os.environ,
            'RIVERFAHRPLAN_NATIVE_TRACE_MEMORY': '1' if enabled else '0'})
        assert result.returncode == 2, result.stderr
        report = json.loads(result.stdout)
        assert report['summary'] == dict(requested=3, rendered=2, failed=1)
        assert all(v == 0 for v in report['retained_after'].values())
        outputs.append({str(p.relative_to(output)): p.read_bytes()
                        for p in (output/'rivers').glob('*/river.*')})
        prefix = 'Rust: memory trace '
        traces = [json.loads(line[len(prefix):]) for line in result.stderr.splitlines()
                  if line.startswith(prefix)]
        if not enabled:
            assert traces == []
            continue
        assert next(t for t in traces if t['event'] == 'batch_begin')['details']['river_ids'] == plan['river_ids']
        for identity in ('QTEST', 'QOTHER'):
            events = [t for t in traces if t['river_id'] == identity]
            names = [t['event'] for t in events]
            for phase in ('start', 'features', 'side_networks', 'branches', 'result',
                          'before_dataset_release', 'after_dataset_release',
                          'before_model_release', 'after_model_release'):
                assert phase in names
            assert names.index('before_dataset_release') < names.index('after_dataset_release')
            released = next(t for t in events if t['event'] == 'after_dataset_release')
            if workers > 1:
                assert released['details']['store_dataset_estimated_bytes'] == 0
        cleanup = next(t for t in traces if t['event'] == 'batch_cleanup_complete')
        assert cleanup['details']['store_values'] == 0
        assert cleanup['details']['store_json_serialized_bytes'] == 0
        if workers > 1:
            materialized = [t for t in traces if t['event'] == 'subset_materialized']
            assert {t['river_id'] for t in materialized} == set(plan['river_ids'])
            assert all(t['details']['nodes'] > 0 for t in materialized if t['river_id'] != 'QABSENT')
        assert all(set(t['process']) <= {'rss_kib', 'peak_rss_kib', 'swap_kib'} for t in traces)
    assert outputs[0] == outputs[1]
