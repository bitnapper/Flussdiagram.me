"""Regional entry, review-state compatibility and bounded native scheduling."""
import json
from pathlib import Path
import shutil
import sys

import pytest

from riverfahrplan import regional
from riverfahrplan.build_cache import DatasetFingerprints
from riverfahrplan.build_deferrals import BuildDeferrals, DEFERRALS
from riverfahrplan.catalogue import build_catalogue, catalogue_for_publication
from test_native_river_build import worker, osmium, prepare, pbf_fixtures, data, execute
from test_native_runtime_profile import configured, call


def checked(run, target):
    assert run.returncode == 0, run.stderr
    report = json.loads(run.stdout)
    assert report == json.loads((target/'build-report.json').read_text())
    assert report['completed'] and all(n == 0 for n in report['retained_after'].values())
    return report


def review_case(tmp_path, osmium, identity):
    dataset = data()
    for objects in (dataset.ways, dataset.relations):
        for obj in objects.values():
            if obj.tags.get('wikidata') == 'QTEST': obj.tags['wikidata'] = identity
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    target = tmp_path/'native'
    plan = prepare.plan([source], [identity, 'QOTHER'], target, osmium_command=osmium, publication=True)
    plan['review'] = dict(state_path=str(tmp_path/'native-review-state.json'), decisions=DEFERRALS)
    plan['jobs'] = 'auto'
    subset = regional.RegionalDatasetIndex(dataset).subset_for(identity)
    fingerprint = DatasetFingerprints().signature(subset, {}, {'review_schema': 1})
    return dataset, plan, fingerprint


@pytest.mark.parametrize('identity', sorted(DEFERRALS))
@pytest.mark.parametrize('existing', [False, True])
def test_python_review_baselines_survive_native_changes_and_cleanup(identity, existing, worker, osmium, tmp_path):
    dataset, plan, fingerprint = review_case(tmp_path, osmium, identity); target = Path(plan['output_path'])
    if existing:
        previous = BuildDeferrals(target); previous.result(identity, 'Testfluss', fingerprint); previous.save()
    first = checked(execute(worker, plan), target)
    row = first['rivers'][0]
    assert row['status'] == 'deferred' and row['review']['baseline_created'] == (not existing)
    assert row['review']['current_data_fingerprint'] == fingerprint
    assert first['summary']['deferred_rivers'] == 1 and first['summary']['failed'] == 0
    assert first['summary']['rendered'] == 1 and sum(b['jobs'] for b in first['batches']) == 1
    assert not (target/'rivers'/identity).exists()
    state = Path(plan['review']['state_path']); before = state.read_bytes()
    plan['incremental'] = True
    second = checked(execute(worker, plan), target)
    assert second['cache']['reused'] == 1 and second['batches'] == [] and state.read_bytes() == before
    next(iter(dataset.nodes.values())).lon += .001
    changed_source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'changed.pbf', osmium)
    plan['paths'] = [str(changed_source)]
    changed = checked(execute(worker, plan), target); row = changed['rivers'][0]
    assert row['status'] == 'review_required' and row['review']['reviewed_data_fingerprint'] == fingerprint
    assert changed['summary']['review_required_rivers'] == 1 and state.read_bytes() == before
    expected = BuildDeferrals(target).result(identity, row['name'], row['review']['current_data_fingerprint'])
    assert {k: row[k] for k in expected} == expected
    shutil.rmtree(target); plan['incremental'] = False
    again = checked(execute(worker, plan), target)
    assert again['rivers'][0]['status'] == 'review_required' and state.read_bytes() == before


def test_native_review_is_opt_in_and_all_deferred_has_no_batches(worker, osmium, tmp_path):
    _, plan, _ = review_case(tmp_path, osmium, 'Q258109'); target = Path(plan['output_path'])
    plan['river_ids'] = ['Q258109']
    result = checked(execute(worker, plan), target)
    assert result['summary']['rendered'] == 0 and result['summary']['deferred'] == 1
    assert result['batches'] == [] and result['cache']['rebuilt'] == 0
    plan.pop('review'); plan['incremental'] = True
    result = checked(execute(worker, plan), target)
    assert result['summary']['rendered'] == 1


@pytest.mark.parametrize('invalid', ['json', 'schema', 'rivers', 'fingerprint', 'symlink', 'inside', 'locked'])
def test_invalid_or_locked_review_preserves_state_and_output(invalid, worker, osmium, tmp_path):
    _, plan, _ = review_case(tmp_path, osmium, 'Q258109'); target = Path(plan['output_path'])
    state = Path(plan['review']['state_path'])
    state.write_text(json.dumps({'schema_version': 1, 'rivers': {}}))
    lock = None
    if invalid == 'json': state.write_text('invalid')
    if invalid == 'schema': state.write_text('{"schema_version":2,"rivers":{}}')
    if invalid == 'rivers': state.write_text('{"schema_version":1,"rivers":[]}')
    if invalid == 'fingerprint': state.write_text('{"schema_version":1,"rivers":{"Q258109":{}}}')
    if invalid == 'symlink':
        other = tmp_path/'state.json'; state.rename(other); state.symlink_to(other)
    if invalid == 'inside': plan['review']['state_path'] = str(target/'review.json')
    if invalid == 'locked':
        import fcntl
        lock = Path(str(state)+'.lock').open('w'); fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = state.read_bytes()
    try:
        run = execute(worker, plan)
        assert run.returncode == 1 and not target.exists() and state.read_bytes() == before
    finally:
        if lock is not None: lock.close()


@pytest.mark.parametrize('jobs', [0, 33, -1, True, 'bad', '1'])
def test_invalid_native_jobs_are_rejected(jobs, worker, osmium, tmp_path):
    _, plan, _ = review_case(tmp_path, osmium, 'Q258109'); plan['jobs'] = jobs
    run = execute(worker, plan)
    assert run.returncode == 1 and not Path(plan['output_path']).exists()


def cli(configured, worker, extra=()):
    _, baseline, runtime = configured
    return ['regional', '--build-engine', 'rust', '--runtime-config', str(runtime), '--rust-command', worker,
            '--pbf-input', baseline['paths'][0], '--output', baseline['output_path'],
            '--osmium-command', baseline['osmium_command'], *extra]


@pytest.mark.parametrize('explicit', [False, True])
@pytest.mark.parametrize('explicit_engine', [False, True])
def test_standard_cli_uses_native_pipeline_and_preserves_cache(configured, worker, monkeypatch, explicit, explicit_engine):
    def unexpected(*a, **kw): raise AssertionError('Python PBF/model path must not run')
    monkeypatch.setattr(regional, 'load_pbf_dataset', unexpected)
    monkeypatch.setattr(regional, 'build_regional_site', unexpected)
    extra = ['--region-bbox', '9.98,49.99,10.02,50.03', '--jobs', 'auto']
    if explicit: extra += ['--wikidata-id', 'QTEST']
    argv = cli(configured, worker, extra)
    if not explicit_engine:
        del argv[1:3]
    monkeypatch.setattr(sys, 'argv', argv)
    output = Path(configured[1]['output_path']); output.mkdir()  # operational cleanup leaves empty root
    assert regional.main() == 0
    first = json.loads((output/'build-report.json').read_text())
    assert first['workers'] <= 4 and first['job_limits']['mode'] == 'auto'
    assert (output/'site/index.html').exists() and first['summary']['failed_rivers'] == 0
    monkeypatch.setattr(sys, 'argv', argv+['--incremental', '--quiet'])
    assert regional.main() == 0
    second = json.loads((output/'build-report.json').read_text())
    assert second['cache']['reused'] == first['summary']['rendered'] and second['batches'] == []
    if explicit:
        source = data(); expected = catalogue_for_publication(build_catalogue(source), {'QTEST'}, [9.98,49.99,10.02,50.03])
        actual = json.loads((output/'site/catalogue.geojson').read_text())
        # No standing water exists in this fixture.
        assert actual == expected


@pytest.mark.parametrize('extra', [['--resume'], ['--standalone-svg'], ['--catchments', 'nlwkn'],
    ['--stylesheet', 'custom.css'], ['--model-backend', 'native'], ['--jobs', '33']])
def test_standard_cli_rejects_unsupported_options_before_output(configured, worker, monkeypatch, extra):
    monkeypatch.setattr(sys, 'argv', cli(configured, worker, extra))
    with pytest.raises(SystemExit) as error: regional.main()
    assert error.value.code == 2 and not Path(configured[1]['output_path']).exists()


@pytest.mark.parametrize('strict', [False, True])
def test_regional_failure_exit_matches_existing_cli(configured, worker, monkeypatch, strict):
    extra = ['--wikidata-id', 'QABSENT']+(['--fail-on-render-error'] if strict else [])
    monkeypatch.setattr(sys, 'argv', cli(configured, worker, extra))
    assert regional.main() == int(strict)
    output = Path(configured[1]['output_path'])
    assert json.loads((output/'build-report.json').read_text())['summary']['failed_rivers'] == 1


@pytest.mark.parametrize('extra', [['--jobs', '0'], ['--jobs', '33'], ['--jobs', 'auto', '--workers', '2'],
    ['--publication-bbox', '0,0,1,1'], ['--publication', '--publication-bbox', '0,0,0,1']])
def test_native_cli_checks_new_option_contracts(configured, worker, extra):
    args, baseline, _ = configured
    assert call(worker, args+extra).returncode == 1
    assert not Path(baseline['output_path']).exists()


@pytest.mark.parametrize('automatic', [False, True])
def test_publication_bbox_requires_explicit_publication_plan(automatic, configured, worker):
    _, plan, _ = configured
    plan['publication_bbox'] = [0,0,1,1]
    if automatic:
        plan['river_ids'] = []; plan['selection'] = {}; plan['publication'] = True
        plan['svg_request']['plan_request']['embedded'] = True
    run = execute(worker, plan)
    assert run.returncode == 1 and not Path(plan['output_path']).exists()
