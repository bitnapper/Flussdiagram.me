"""Optional diagnostics identify batch lifetimes without changing publication."""
import hashlib
import math
from pathlib import Path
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
        runtime = report['runtime']
        assert runtime['sha256'] == hashlib.sha256(Path(worker).read_bytes()).hexdigest()
        assert Path(runtime['executable']).resolve() == Path(worker).resolve()
        assert runtime['feature_trace_schema'] == 1
        assert runtime['package_version']
        assert json.loads((output/'build-report.json').read_text())['runtime'] == runtime
        identities = [json.loads(line.removeprefix('Rust: runtime '))
                      for line in result.stderr.splitlines() if line.startswith('Rust: runtime ')]
        assert identities == [runtime]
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
            steps = ('passage_input', 'passage_nodes', 'polygon_route', 'passage_polygons',
                     'network_projection', 'structure_input', 'structure_events',
                     'crossing_input', 'crossings', 'dam_boundaries')
            measured = [t for t in events if t['event'].startswith('features_step_')]
            assert [(t['event'], t['details']['step']) for t in measured] == [
                (event, step) for step in steps for event in ('features_step_begin', 'features_step_end')]
            assert names.index('start') < names.index('features_step_begin') < names.index('features')
            for t in measured:
                if t['event'] == 'features_step_end':
                    assert t['details']['status'] == 'ok'
                    assert math.isfinite(t['details']['seconds']) and t['details']['seconds'] >= 0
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


def test_feature_trace_reports_failed_step(worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    plan = prepare.plan([source], ['QTEST'], tmp_path/'failed',
                        osmium_command=osmium, workers=1, batch_size=1)
    # Fail in the feature projection adapter, after native dataset preparation.
    plan['model_configuration']['features']['network_feature_specs'] = None
    result = execute(worker, plan, env={**os.environ, 'RIVERFAHRPLAN_NATIVE_TRACE_MEMORY': '1'})
    assert result.returncode == 2, result.stderr
    traces = [json.loads(line.removeprefix('Rust: memory trace '))
              for line in result.stderr.splitlines() if line.startswith('Rust: memory trace ')]
    ended = [t for t in traces if t['event'] == 'features_step_end']
    assert ended[-1]['details']['step'] == 'network_projection'
    assert ended[-1]['details']['status'] == 'error'
    assert json.loads(result.stdout)['rivers'][0]['status'] == 'error'
