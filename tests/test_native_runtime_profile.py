"""Installed native defaults and plans match the independent Python preparation."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from test_native_river_build import worker, osmium, prepare, pbf_fixtures, data
from test_graph_rust import module, ROOT

export = module('native_defaults_reference', ROOT/'scripts/export-native-defaults.py')


def test_compiled_profile_matches_reference(monkeypatch):
    actual = json.loads((ROOT/'rust/catalogue-geometry/native-defaults.json').read_text())
    assert actual == json.loads(json.dumps(export.defaults()))
    text = json.dumps(actual)
    assert 'site-packages' not in text and '/root/' not in text
    def plain_sum(values, start=0):
        result = start
        for value in values: result += value
        return result
    monkeypatch.setattr('builtins.sum', plain_sum)
    assert actual == json.loads(json.dumps(export.defaults()))


def test_portable_profile_matches_executable_reference_plan():
    """Compare independent composition, retaining executable host validation."""
    from dataclasses import asdict
    from riverfahrplan import svg_renderer
    from riverfahrplan.build_deferrals import DEFERRALS
    plan = prepare.plan([], [], Path('/unused'))
    model = plan['model_configuration']
    for stage in ('start', 'transfers', 'side_networks', 'branches'):
        model[stage]['sum_mode'] = 'compensated'
    for stage in ('features', 'branches'):
        model[stage]['geos_library'] = None
        model[stage]['geos_version'] = None
    model['start']['geodesic_runtime']['library'] = None
    model['start']['geodesic_runtime']['version'] = None
    expected = dict(schema_version=1, profile='reference-20261020',
                    filters=plan['filters'], casefold=plan['casefold'], whitespace=plan['whitespace'],
                    model_configuration=model, svg_request=plan['svg_request'],
                    layouts={name: asdict(layout) for name, layout in svg_renderer.SVG_LAYOUT_PRESETS.items()},
                    review_decisions=DEFERRALS)
    assert json.dumps(export.defaults(), ensure_ascii=False, separators=(',', ':')) == json.dumps(
        expected, ensure_ascii=False, separators=(',', ':'))


@pytest.fixture
def configured(tmp_path, osmium):
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    output = tmp_path/'output'
    baseline = prepare.plan([source], ['QTEST'], output, osmium_command=osmium)
    model = baseline['model_configuration']; geod = model['start']['geodesic_runtime']
    runtime = dict(schema_version=1, geos_library=model['features']['geos_library'],
                   geos_version=model['features']['geos_version'], proj_library=geod['library'], proj_version=geod['version'])
    path = tmp_path/'runtime.json'; path.write_text(json.dumps(runtime))
    args = ['--native-build', '--runtime-config', str(path), '--pbf-input', str(source),
            '--river-id', 'QTEST', '--output', str(output), '--osmium-command', osmium]
    return args, baseline, path


def call(worker, args, env=None, cwd=None):
    return subprocess.run([worker, *args], capture_output=True, text=True, timeout=120, env=env, cwd=cwd)


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('publication', [False, True])
def test_native_prepared_plan_matches_python(configured, worker, tmp_path, layout, scale, publication):
    args, baseline, runtime = configured
    path = tmp_path/'plan.json'
    args += ['--plan', str(path), '--layout-preset', layout, '--vertical-scale', scale,
             '--workers', '1', '--batch-size', '2', '--native-cache-mib', '1024', '--file-limit-mib', '128',
             '--incremental', '--areas', '--waterbodies']
    if publication: args += ['--publication']
    result = call(worker, args); assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['plan'] == str(path)
    expected = prepare.plan(baseline['paths'], ['QTEST'], baseline['output_path'], osmium_command=baseline['osmium_command'],
                            layout_preset=layout, vertical_scale=scale, workers=1, batch_size=2,
                            retained_limit_bytes=1024**3, file_limit_bytes=128*1024**2,
                            incremental=True, areas=True, waterbodies=True, publication=publication)
    # The portable profile selects compensated sums on every host Python.
    for stage in ('start', 'transfers', 'side_networks', 'branches'):
        expected['model_configuration'][stage]['sum_mode'] = 'compensated'
    if expected.get('website') is None:
        expected.pop('website', None)
    assert json.loads(path.read_text()) == json.loads(json.dumps(expected))
    assert not Path(baseline['output_path']).exists()
    assert call(worker, args).returncode == 1


@pytest.mark.parametrize('extra', [['--workers', '0'], ['--workers', '33'], ['--batch-size', '0'],
                                  ['--native-cache-mib', '0'], ['--file-limit-mib', '0'],
                                  ['--layout-preset', 'other'], ['--vertical-scale', 'other'],
                                  ['--unknown'], ['--workers'], ['--areas', '--areas'],
                                  ['--website'], ['--web-assets', '/tmp'], ['--site-url', 'https://example.org/']])
def test_invalid_options_do_not_touch_output(configured, worker, tmp_path, extra):
    args, baseline, runtime = configured
    result = call(worker, args+extra)
    assert result.returncode == 1 and not Path(baseline['output_path']).exists()


@pytest.mark.parametrize('field', ['geos_version', 'proj_version', 'geos_library', 'proj_library', 'schema_version'])
def test_runtime_mismatch_precedes_outputs(configured, worker, tmp_path, field):
    args, baseline, path = configured
    runtime = json.loads(path.read_text()); runtime[field] = 999 if field == 'schema_version' else 'invalid'
    path.write_text(json.dumps(runtime)); plan = tmp_path/'plan.json'
    result = call(worker, args+['--plan', str(plan)])
    assert result.returncode == 1 and not plan.exists() and not Path(baseline['output_path']).exists()


def test_multiple_inputs_and_ids_are_preserved(configured, worker, tmp_path):
    args, baseline, runtime = configured
    path = tmp_path/'plan.json'
    result = call(worker, args+['--plan', str(path), '--pbf-input', baseline['paths'][0], '--river-id', 'QOTHER'])
    assert result.returncode == 0, result.stderr
    actual = json.loads(path.read_text())
    assert actual['paths'] == baseline['paths']*2 and actual['river_ids'] == ['QTEST', 'QOTHER']


def test_direct_entry_reuses_checkpoints(configured, worker):
    args, baseline, runtime = configured
    first = call(worker, args+['--publication']); assert first.returncode == 0, first.stderr
    root = Path(baseline['output_path']); before = (root/'site/manifest.json').read_bytes()
    second = call(worker, args+['--publication', '--incremental']); assert second.returncode == 0, second.stderr
    report = json.loads(second.stdout)
    assert report['completed'] and report['cache']['reused'] == 1 and report['batches'] == []
    assert report['publication']['cache_status'] == 'reused'
    assert (root/'site/manifest.json').read_bytes() == before


def test_installed_binary_and_external_native_libraries_need_no_python(configured, worker, tmp_path):
    args, baseline, path = configured
    native = tmp_path/'installed'; native.mkdir(); binary = native/'riverfahrplan-catalogue-geometry'
    subprocess.run(['sh', str(ROOT/'scripts/install-native-runtime.sh'), str(native), worker], check=True)
    binary = native/'bin/riverfahrplan-catalogue-geometry'
    runtime = json.loads(path.read_text())
    for field in ('geos_library', 'proj_library'):
        source = Path(runtime[field]); target = native/(field+'-libs'); shutil.copytree(source.parent, target)
        runtime[field] = str(target/source.name)
    path.write_text(json.dumps(runtime))
    guards = tmp_path/'guards'; guards.mkdir(); marker = tmp_path/'called'
    for name in ('python', 'python3', 'python3.12'):
        guard = guards/name; guard.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); guard.chmod(0o755)
    result = call(str(binary), args+['--publication'], {**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}, cwd=native)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['completed'] and all(v == 0 for v in report['retained_after'].values())
    assert not marker.exists()


def test_help_is_native(worker):
    result = call(worker, ['--native-build', '--help'])
    assert result.returncode == 0 and '--runtime-config' in result.stdout


@pytest.mark.parametrize('url', ['https://flussdiagram.me/', 'https://example.org/sub'])
def test_native_website_plan_and_execution(configured, worker, tmp_path, url):
    from riverfahrplan.resources import default_web_dir
    args, baseline, runtime = configured
    assets = Path(str(default_web_dir())).resolve()
    args += ['--website', '--web-assets', str(assets), '--site-url', url]
    path = tmp_path/'website-plan.json'
    prepared = call(worker, args+['--plan', str(path)])
    assert prepared.returncode == 0, prepared.stderr
    expected = prepare.plan(baseline['paths'], ['QTEST'], baseline['output_path'],
                            osmium_command=baseline['osmium_command'], website=True,
                            web_assets=assets, site_url=url)
    for stage in ('start', 'transfers', 'side_networks', 'branches'):
        expected['model_configuration'][stage]['sum_mode'] = 'compensated'
    assert json.loads(path.read_text()) == json.loads(json.dumps(expected))
    built = call(worker, args); assert built.returncode == 0, built.stderr
    report = json.loads(built.stdout)
    assert report['publication']['website']['enabled']
    root = Path(baseline['output_path'])
    assert (root/'site/index.html').is_file() and (root/'site/rivers/QTEST.html').is_file()
    cached = call(worker, args+['--incremental']); assert cached.returncode == 0, cached.stderr
    assert json.loads(cached.stdout)['publication']['cache_status'] == 'reused'
