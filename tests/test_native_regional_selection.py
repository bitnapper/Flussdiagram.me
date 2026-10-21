"""Automatic native selection must match independent Python catalogue filtering."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from riverfahrplan.catalogue import build_catalogue, catalogue_for_publication
from riverfahrplan.osm import OsmDataset
from test_native_river_build import worker, osmium, prepare, pbf_fixtures, data, execute
from test_native_runtime_profile import configured, call


def identities(catalogue):
    return sorted(f['properties'].get('river_id') or f['properties']['wikidata_id']
                  for f in catalogue['features'])


def selected_plan(source, output, osmium, bbox=None, excluded=(), publication=False):
    plan = prepare.plan([source], [], output, osmium_command=osmium, publication=publication)
    plan['selection'] = dict(region_bbox=bbox, exclude_river_ids=list(excluded))
    return plan


def report(run, target):
    assert run.returncode in (0, 2), run.stderr
    result = json.loads(run.stdout)
    assert result == json.loads((target/'build-report.json').read_text())
    assert result['completed'] and all(v == 0 for v in result['retained_after'].values())
    return result


def geometry_cases():
    dataset = OsmDataset()
    dataset.merge_json({'elements': [
        {'type': 'node', 'id': 1, 'lon': 0, 'lat': 3},
        {'type': 'node', 'id': 2, 'lon': 3, 'lat': 0},
        {'type': 'node', 'id': 3, 'lon': -1, 'lat': .5},
        {'type': 'node', 'id': 4, 'lon': 2, 'lat': .5},
        {'type': 'node', 'id': 5, 'lon': 0, 'lat': 0},
        {'type': 'node', 'id': 6, 'lon': -1, 'lat': -1},
        {'type': 'way', 'id': 10, 'nodes': [1, 2], 'tags': {'waterway': 'river', 'wikidata': 'Q1'}},
        {'type': 'way', 'id': 20, 'nodes': [3, 4], 'tags': {'waterway': 'stream', 'wikidata': 'Q2'}},
        {'type': 'way', 'id': 30, 'nodes': [6, 5], 'tags': {'waterway': 'river', 'name': 'Boundary touch'}},
        {'type': 'way', 'id': 40, 'nodes': [3, 4], 'tags': {'waterway': 'stream', 'name': 'Relation'}},
        {'type': 'relation', 'id': 70, 'tags': {'type': 'waterway', 'waterway': 'stream', 'name': 'Relation'},
         'members': [{'type': 'way', 'ref': 40, 'role': 'main_stream'}]},
    ]})
    return dataset


@pytest.mark.parametrize('bbox', [None, [0, 0, 1, 1], [1, 1, 2, 2], [1, 1, 2, 1.5],
                                 [-2, -2, -1, -1], [20, 20, 21, 21]])
def test_native_selection_matches_python_geometry(bbox, worker, osmium, tmp_path):
    dataset = geometry_cases(); source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    target = tmp_path/'native'
    plan = selected_plan(source, target, osmium, bbox, publication=True)
    result = report(execute(worker, plan), target)
    expected = build_catalogue(dataset, region_bbox=bbox)
    assert result['selection']['river_ids'] == identities(expected)
    assert [r['river_id'] for r in result['rivers']] == identities(expected)
    rendered = {r['river_id'] for r in result['rivers'] if r['status'] == 'ok'}
    actual = json.loads((target/'site/catalogue.geojson').read_text())
    assert actual == catalogue_for_publication(build_catalogue(dataset), rendered, bbox)
    assert result['selection']['available'] == len(expected['features'])


def public_hashes(target):
    return {p.relative_to(target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in target.rglob('*') if p.is_file() and not p.name.startswith('.')}


def test_discovery_matches_explicit_build_and_cache(worker, osmium, tmp_path):
    dataset = data(); source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    ids = identities(build_catalogue(dataset)); automatic = tmp_path/'automatic'; explicit = tmp_path/'explicit'
    plan = selected_plan(source, automatic, osmium, publication=True)
    first = report(execute(worker, plan), automatic)
    reference = prepare.plan([source], ids, explicit, osmium_command=osmium, publication=True)
    report(execute(worker, reference), explicit)
    assert first['selection']['river_ids'] == ids
    assert public_hashes(automatic/'site') == public_hashes(explicit/'site')
    plan['incremental'] = True
    cached = report(execute(worker, plan), automatic)
    assert cached['cache']['reused'] == len(ids) and cached['batches'] == []
    assert cached['publication']['cache_status'] == 'reused'
    plan['selection']['exclude_river_ids'] = ['QTEST', 'QABSENT']
    changed = report(execute(worker, plan), automatic)
    assert changed['selection']['excluded_river_ids'] == ['QTEST']
    assert changed['selection']['river_ids'] == [i for i in ids if i != 'QTEST']
    assert changed['cache']['reused'] == len(ids)-1 and changed['batches'] == []
    assert not (automatic/'site/rivers/QTEST').exists()
    assert (automatic/'rivers/QTEST/river.json').exists()  # private checkpoint remains reusable
    assert identities(json.loads((automatic/'site/catalogue.geojson').read_text())) == ids
    plan['selection']['exclude_river_ids'] = []
    restored = report(execute(worker, plan), automatic)
    assert restored['cache']['reused'] == len(ids) and restored['batches'] == []
    assert public_hashes(automatic/'site') == public_hashes(explicit/'site')


def test_bbox_change_reuses_core_but_republishes_catalogue(worker, osmium, tmp_path):
    dataset = data(); source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
    target = tmp_path/'native'; plan = selected_plan(source, target, osmium, [9.98, 49.99, 10.02, 50.03], publication=True)
    first = report(execute(worker, plan), target)
    plan['incremental'] = True; plan['selection']['region_bbox'] = [9.97, 49.98, 10.03, 50.04]
    second = report(execute(worker, plan), target)
    assert first['selection']['river_ids'] == second['selection']['river_ids']
    assert second['cache']['reused'] == len(first['rivers']) and second['batches'] == []
    assert second['publication']['cache_status'] == 'published'
    assert json.loads((target/'site/catalogue.geojson').read_text())['region_bbox'] == plan['selection']['region_bbox']


@pytest.mark.parametrize('selection', [dict(region_bbox=[0, 0, 0, 1]), dict(region_bbox=[0, 1, 1, 0]),
    dict(region_bbox=[0, 1, 2]), dict(region_bbox=[0, 1, 2, 3, 4]),
    dict(exclude_river_ids=['Q1', 'Q1']), dict(exclude_river_ids=['../Q1']), dict(unknown=True)])
def test_invalid_selection_never_creates_output(selection, worker, osmium, tmp_path):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    target = tmp_path/'native'; plan = selected_plan(source, target, osmium); plan['selection'] = selection
    run = execute(worker, plan)
    assert run.returncode == 1 and not target.exists()


@pytest.mark.parametrize('extra', [['--all-rivers'], ['--region-bbox', '0,0,1,1'],
    ['--exclude-river-id', 'Q1'], ['--all-rivers', '--all-rivers']])
def test_cli_rejects_mixed_selection(configured, worker, extra):
    args, baseline, _ = configured
    assert call(worker, args+extra).returncode == 1
    assert not Path(baseline['output_path']).exists()


@pytest.mark.parametrize('bbox', ['0,0,0,1', 'NaN,0,1,1', '0,0,inf,1', '0,1,2', 'text'])
def test_cli_rejects_invalid_bbox(configured, worker, bbox):
    args, baseline, _ = configured; index = args.index('--river-id'); del args[index:index+2]
    assert call(worker, args+['--all-rivers', '--region-bbox', bbox]).returncode == 1
    assert not Path(baseline['output_path']).exists()


def test_cli_prepares_unresolved_plan_and_builds_without_python(configured, worker, tmp_path):
    args, baseline, _ = configured; index = args.index('--river-id'); del args[index:index+2]
    args += ['--all-rivers', '--exclude-river-id', 'QOTHER', '--region-bbox', '9.98,49.99,10.02,50.03']
    path = tmp_path/'plan.json'; result = call(worker, args+['--plan', str(path)])
    assert result.returncode == 0, result.stderr
    plan = json.loads(path.read_text()); assert plan['river_ids'] == []
    assert plan['selection'] == dict(region_bbox=[9.98, 49.99, 10.02, 50.03], exclude_river_ids=['QOTHER'])
    guards = tmp_path/'guards'; guards.mkdir(); marker = tmp_path/'python-called'
    for name in ('python', 'python3', 'python3.12'):
        script = guards/name; script.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); script.chmod(0o755)
    run = call(worker, args, env={**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}, cwd=tmp_path)
    result = report(run, Path(baseline['output_path']))
    assert 'QTEST' in result['selection']['river_ids'] and 'QOTHER' not in result['selection']['river_ids']
    assert not marker.exists()
