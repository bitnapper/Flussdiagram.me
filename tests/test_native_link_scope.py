"""A bounded build must not invent fallback links to unbuilt OSM-only rivers."""
import json

import pytest

from riverfahrplan import pipeline, regional
from test_native_river_build import execute, prepare, worker, osmium, pbf_fixtures, reference


def branch(output):
    river = json.loads((output/'rivers/QTEST/river.json').read_bytes())
    return next(b for b in river['branches'] if b['way_id'] == 200)


def run(worker, plan):
    result = execute(worker, plan)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['completed'] and report['summary']['failed'] == 0
    return report


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('batch_size', [1, 4])
@pytest.mark.parametrize('scope', ['unselected', 'selected', 'deferred'])
def test_fallback_link_matches_selected_non_deferred_python_targets(scope, workers, batch_size, worker, osmium, tmp_path):
    dataset = reference.load_case('simple_river.json')
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    selected = ['QTEST'] + ([] if scope == 'unselected' else ['W200'])
    output = tmp_path/'native'
    plan = prepare.plan([source], selected, output, osmium_command=osmium,
                        workers=workers, batch_size=batch_size)
    if scope == 'deferred':
        plan['review'] = dict(state_path=str(tmp_path/'review.json'),
                             decisions={'W200': dict(category='test', reason='explicitly deferred')})
    report = run(worker, plan)
    index = regional.RegionalDatasetIndex(dataset)
    targets = set(selected) - ({'W200'} if scope == 'deferred' else set())
    links = {wid: rid for wid, rid in index.way_river_ids.items() if rid in targets}
    expected = tmp_path/'reference'
    expected.mkdir()
    pipeline.process('QTEST', index.subset_for('QTEST'), expected/'river.json', expected/'river.svg',
                     way_river_ids=links, layout_preset='metro', waterway_link_mode='host')
    assert (output/'rivers/QTEST/river.json').read_bytes() == (expected/'river.json').read_bytes()
    assert (output/'rivers/QTEST/river.svg').read_bytes() == (expected/'river.svg').read_bytes()
    assert branch(output)['river_id'] == ('W200' if scope == 'selected' else None)
    if scope == 'deferred':
        assert next(r for r in report['rivers'] if r['river_id'] == 'W200')['status'] == 'deferred'


def test_changing_selected_link_targets_invalidates_native_checkpoint(worker, osmium, tmp_path):
    dataset = reference.load_case('simple_river.json')
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    output = tmp_path/'native'
    plan = prepare.plan([source], ['QTEST'], output, osmium_command=osmium)
    run(worker, plan)
    assert branch(output)['river_id'] is None
    plan['incremental'] = True
    plan['river_ids'] = ['QTEST', 'W200']
    changed = run(worker, plan)
    assert changed['cache']['reused'] == 0 and changed['cache']['rebuilt'] == 2
    assert branch(output)['river_id'] == 'W200'
    plan['river_ids'] = ['QTEST']
    changed = run(worker, plan)
    assert changed['cache']['reused'] == 0 and changed['cache']['rebuilt'] == 1
    assert branch(output)['river_id'] is None
