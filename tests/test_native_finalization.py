"""Finalization keeps raw data, releases model indices, and logs without tracing."""
import json
import os

import pytest

from test_native_global_publication import checked_site
from test_native_website import configured
from test_native_river_build import execute, worker, osmium


@pytest.mark.parametrize('trace', [False, True])
def test_finalization_lifetime_and_checkpoints(trace, worker, osmium, tmp_path):
    plan, root, _ = configured(tmp_path, osmium)
    process = execute(worker, plan, env={**os.environ,
        'RIVERFAHRPLAN_NATIVE_TRACE_MEMORY': '1' if trace else '0'})
    report = checked_site(process, root)
    assert report['waterbodies']['count'] > 0
    assert report['publication']['catalogue_features'] > 0
    lines = [line for line in process.stderr.splitlines()
             if line.startswith('Rust: finalization ')]
    phases = ('release_river_state', 'waterbodies', 'waterbody_plan',
              'waterbody_catalogue', 'waterbody_inputs', 'waterbody_geometry_index',
              'waterbody_polygons', 'waterbody_union_metrics', 'waterbody_parse',
              'waterbody_artifacts', 'waterbody_encode', 'waterbody_publish',
              'waterbody_install', 'publication',
              'manifest', 'catalogue', 'catalogue_tiles', 'website',
              'website_objects', 'website_html', 'website_sitemaps',
              'site_install', 'release_dataset', 'build_report')
    for phase in phases:
        begin = [i for i, line in enumerate(lines) if line.startswith(
            f'Rust: finalization {phase} started;')]
        end = [i for i, line in enumerate(lines) if line.startswith(
            f'Rust: finalization {phase} completed in ')]
        assert len(begin) == len(end) == 1
        assert begin[0] < end[0]
    assert 'release_river_state completed' in lines[1]
    assert 'build_report completed' in lines[-1]
    traces = [json.loads(line.removeprefix('Rust: memory trace '))
              for line in process.stderr.splitlines()
              if line.startswith('Rust: memory trace ')]
    if not trace:
        assert traces == []
        return
    released = next(t['details'] for t in traces
                    if t['event'] == 'finalization_river_state_released')
    assert released['store_regional_estimated_bytes'] == 0
    assert released['store_area_estimated_bytes'] == 0
    assert released['store_datasets'] == 1
    assert released['store_dataset_estimated_bytes'] > 0
    emptied = next(t['details'] for t in traces
                   if t['event'] == 'finalization_dataset_released')
    assert all(value == 0 for value in emptied.values())
