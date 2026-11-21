"""Operational routing with local command doubles; never upload or notify externally."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).parents[1]


@pytest.fixture
def project(tmp_path):
    root = tmp_path/'project'; root.mkdir()
    for relative in ['scripts/build.sh', 'scripts/upload.sh', 'scripts/project-config.sh', 'scripts/notify-job.sh',
                     'scripts/native-build-with-catchments.sh', 'scripts/create-native-runtime-config.py',
                     'src/riverfahrplan/console_progress.py']:
        target = root/relative; target.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT/relative, target)
    commands = root/'commands'; commands.mkdir(); log = root/'calls.jsonl'
    program = '''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
name=Path(sys.argv[0]).name;args=sys.argv[1:]
with Path(os.environ['CALL_LOG']).open('a') as f:f.write(json.dumps([name,args])+'\\n')
if name=='riverfahrplan-regional-build':
 output=None
 for i,arg in enumerate(args):
  if arg=='--output':output=args[i+1]
  if arg.startswith('--output='):output=arg.split('=',1)[1]
 out=Path(output);out.mkdir(exist_ok=True)
 if os.environ.get('MOCK_BUILD_FAIL'):raise SystemExit(7)
 (out/'build-report.json').write_text(json.dumps({'summary':{'rendered_rivers':3,'failed_rivers':0,'requested_rivers':3},'cache':{'reused':2}}))
 (out/'site').mkdir(exist_ok=True)
 summary=os.environ.get('RIVERFAHRPLAN_BUILD_SUMMARY')
 if summary:Path(summary).write_text('Build-Abschluss:\\n')
if name=='riverfahrplan-catchments' and os.environ.get('MOCK_CATCHMENT_FAIL'):raise SystemExit(9)
'''
    for name in ['riverfahrplan-regional-build', 'riverfahrplan-catchments', 'apprise', 'rsync']:
        path = commands/name; path.write_text(program); path.chmod(0o755)
    worker = root/'worker'; worker.write_text('#!/bin/sh\nexit 0\n'); worker.chmod(0o755)
    runtime = root/'runtime.json'; runtime.write_text('{}')
    config = root/'test.conf'; config.write_text("BUILD_OUTPUT='dist-test'\nBUILD_JOBS=auto\n")
    source = root/'input.pbf'; source.write_bytes(b'fixture')
    env = {**os.environ, 'RIVERFAHRPLAN_CONFIG': str(config), 'PATH': str(commands)+os.pathsep+os.environ['PATH'], 'CALL_LOG': str(log)}
    return root, config, source, env, log


def configure(project, engine='rust', catchments='none', extra=''):
    root, config, *_ = project
    config.write_text(f"BUILD_OUTPUT='dist-test'\nBUILD_JOBS=auto\nBUILD_ENGINE={engine}\nBUILD_CATCHMENTS={catchments}\nBUILD_RUST_COMMAND='{root/'worker'}'\nBUILD_RUNTIME_CONFIG='{root/'runtime.json'}'\n"+extra)


def calls(project):
    p = project[-1]
    return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


@pytest.mark.parametrize('incremental', [False, True])
@pytest.mark.parametrize('catchments', ['none', 'nlwkn'])
@pytest.mark.parametrize('equals_output', [False, True])
@pytest.mark.parametrize('explicit_engine', [False, True])
def test_native_operational_build_routes_correctly(project, incremental, catchments, equals_output, explicit_engine):
    configure(project, catchments=catchments); root, _, source, env, _ = project
    if not explicit_engine:
        config = project[1]
        config.write_text(config.read_text().replace('BUILD_ENGINE=rust\n', ''))
    output = root/'dist-override'; output.mkdir(); (output/'build-report.json').write_text('{}'); (output/'old').write_text('old')
    review = root/'dist-override-review-state.json'; review.write_text('preserve')
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source),
                             *(['--output=dist-override'] if equals_output else ['--output', 'dist-override']),
                             *(['--incremental'] if incremental else [])], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (output/'old').exists() == incremental and review.read_text() == 'preserve'
    invocations = calls(project); name, args = next(c for c in invocations if c[0] == 'riverfahrplan-regional-build')
    assert args[args.index('--build-engine')+1] == 'rust' and '--catchments' not in args
    assert args[args.index('--rust-command')+1] == str(root/'worker')
    helper = [a for n,a in invocations if n == 'riverfahrplan-catchments']
    assert bool(helper) == (catchments == 'nlwkn')
    if helper: assert helper[0][helper[0].index('--output')+1] == 'dist-override/site'
    notification = next(a for n,a in invocations if n == 'apprise')
    assert '1 neu gebaut, 2 wiederverwendet' in notification[notification.index('--body')+1]


def test_explicit_python_configuration_is_preserved(project):
    configure(project, engine='python', catchments='nlwkn')
    root, _, source, env, _ = project
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source)], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n,a in calls(project) if n == 'riverfahrplan-regional-build')
    assert '--catchments' in args and args[args.index('--catchments')+1] == 'nlwkn'
    assert args[args.index('--build-engine')+1] == 'python'


@pytest.mark.parametrize('failure', ['runtime', 'worker', 'jobs', 'engine', 'catchments'])
def test_bad_native_configuration_preserves_existing_output(project, failure):
    configure(project); root, config, source, env, _ = project
    config.write_text(config.read_text().replace('BUILD_ENGINE=rust\n', ''))
    if failure == 'runtime': (root/'runtime.json').write_text('')
    if failure == 'worker': (root/'worker').chmod(0o644)
    if failure == 'jobs': config.write_text(config.read_text()+'BUILD_JOBS=33\n')
    if failure == 'engine': config.write_text(config.read_text()+'BUILD_ENGINE=other\n')
    if failure == 'catchments': config.write_text(config.read_text()+'BUILD_CATCHMENTS=other\n')
    output = root/'dist-test'; output.mkdir(); (output/'build-report.json').write_text('{}'); (output/'keep').write_text('keep')
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source)], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 2 and (output/'keep').read_text() == 'keep' and not calls(project)
    if failure == 'runtime':
        assert 'Vorhandenes Hostprofil ist leer' in result.stderr


@pytest.mark.parametrize('explicit_runtime', [False, True])
def test_missing_native_runtime_is_created_once(project, explicit_runtime):
    root, config, source, env, _ = project
    worker = root/'rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry'
    worker.parent.mkdir(parents=True)
    shutil.copy2(root/'worker', worker)
    (root/'config').mkdir()
    runtime = 'custom-runtime.json' if explicit_runtime else 'config/native-runtime.json'
    config.write_text(config.read_text() + "BUILD_CATCHMENTS=none\n")
    generator = root/'scripts/create-native-runtime-config.py'
    generator.write_text("import json, sys\nfrom pathlib import Path\n"
                         "Path(sys.argv[1]).write_text(json.dumps({'schema_version': 1}))\n")
    command = ['sh', 'scripts/build.sh', '--pbf-input', str(source)]
    if explicit_runtime:
        command += ['--runtime-config', runtime]
    env['PYTHON'] = sys.executable
    first = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    assert json.loads((root/runtime).read_text()) == {'schema_version': 1}
    args = next(a for n, a in calls(project) if n == 'riverfahrplan-regional-build')
    assert root/args[args.index('--rust-command')+1] == worker
    assert args[args.index('--runtime-config')+1] == runtime

    generator.write_text("raise SystemExit(99)\n")
    second = subprocess.run([*command, '--incremental'], cwd=root, env=env, capture_output=True, text=True)
    assert second.returncode == 0, second.stderr
    assert json.loads((root/runtime).read_text()) == {'schema_version': 1}


@pytest.mark.parametrize('failure', ['build', 'catchment'])
def test_native_stage_errors_propagate(project, failure):
    configure(project, catchments='nlwkn'); root, _, source, env, _ = project
    env['MOCK_BUILD_FAIL' if failure == 'build' else 'MOCK_CATCHMENT_FAIL'] = '1'
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source)], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == (7 if failure == 'build' else 9)
    invocations = calls(project)
    assert bool([c for c in invocations if c[0] == 'riverfahrplan-catchments']) == (failure != 'build')
    assert 'Build fehlgeschlagen' in next(a for n,a in invocations if n == 'apprise')[1]


@pytest.mark.parametrize('engine', ['python', 'rust', None])
@pytest.mark.parametrize('explicit', [False, True])
def test_upload_uses_public_directory_and_excludes_native_state(project, engine, explicit):
    configure(project, engine=engine); root, _, _, env, _ = project
    if engine is None:
        config = project[1]
        config.write_text(config.read_text().replace('BUILD_ENGINE=None\n', ''))
    expected = 'custom' if explicit else ('dist-test' if engine == 'python' else 'dist-test/site')
    public = root/expected; public.mkdir(parents=True); (public/'web-index.json').write_text('{}'); (public/'rivers').mkdir()
    result = subprocess.run(['sh', 'scripts/upload.sh', '--dry-run', *(['--source', expected] if explicit else [])], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n,a in calls(project) if n == 'rsync')
    assert args[-2] == './'+expected+'/' and '--dry-run' in args
    assert '--exclude=/.native-publication-state.json' in args
    assert not any('.well-known' in a for a in args)


def test_native_upload_never_falls_back_to_private_root(project):
    configure(project); root, _, _, env, _ = project
    private = root/'dist-test'; private.mkdir(); (private/'web-index.json').write_text('{}'); (private/'rivers').mkdir()
    result = subprocess.run(['sh', 'scripts/upload.sh', '--dry-run'], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode != 0 and not any(n == 'rsync' for n,a in calls(project))


def test_cli_engine_override_is_honored(project):
    configure(project, engine='python')
    root, _, source, env, _ = project
    result = subprocess.run(['sh','scripts/build.sh','--build-engine=rust','--rust-command',str(root/'worker'),
        '--runtime-config='+str(root/'runtime.json'),'--pbf-input',str(source),'--jobs=2'], cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n,a in calls(project) if n == 'riverfahrplan-regional-build')
    assert '--build-engine=rust' in args and '--jobs=2' in args and '--catchments' not in args


def test_cli_python_override_does_not_require_native_runtime(project):
    root, _, source, env, _ = project
    (root/'worker').unlink()
    (root/'runtime.json').unlink()
    result = subprocess.run(['sh', 'scripts/build.sh', '--build-engine', 'python',
                             '--pbf-input', str(source)], cwd=root, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n, a in calls(project) if n == 'riverfahrplan-regional-build')
    assert args[args.index('--build-engine')+1] == 'python'
    assert '--catchments' in args


def test_default_rust_jobs_and_memory_are_automatic(project):
    configure(project)
    root, config, source, env, _ = project
    config.write_text(config.read_text().replace('BUILD_JOBS=auto\n', ''))
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source)], cwd=root,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n, a in calls(project) if n == 'riverfahrplan-regional-build')
    assert args[args.index('--jobs')+1] == 'auto'
    assert args[args.index('--native-cache-mib')+1] == 'auto'


@pytest.mark.parametrize('value', ['0', '-1', 'invalid', ''])
def test_bad_memory_budget_stops_before_cleanup(project, value):
    configure(project, extra=f"BUILD_NATIVE_CACHE_MIB='{value}'\n")
    root, _, source, env, _ = project
    output = root/'dist-test'
    output.mkdir()
    (output/'build-report.json').write_text('{}')
    (output/'keep').write_text('existing')
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source)], cwd=root,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 2 and not calls(project)
    assert (output/'keep').read_text() == 'existing'


@pytest.mark.parametrize('override', [[], ['--native-cache-mib', '8192'], ['--native-cache-mib=8192']])
def test_memory_config_and_cli_override(project, override):
    configure(project, extra='BUILD_NATIVE_CACHE_MIB=16384\n')
    root, _, source, env, _ = project
    result = subprocess.run(['sh', 'scripts/build.sh', '--pbf-input', str(source), *override], cwd=root,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = next(a for n, a in calls(project) if n == 'riverfahrplan-regional-build')
    # The wrapper's first explicit value already reflects the effective override.
    assert args[args.index('--native-cache-mib')+1] == ('8192' if override else '16384')


@pytest.mark.parametrize('engine', ['rust', 'python'])
@pytest.mark.parametrize('absolute', [False, True])
@pytest.mark.parametrize('direct', [False, True])
def test_explicit_upload_accepts_native_root_and_site(project, engine, absolute, direct):
    configure(project, engine=engine)
    root, _, _, env, _ = project
    build = root/'dist with spaces'
    public = build/'site'
    (public/'rivers').mkdir(parents=True)
    (public/'web-index.json').write_text('{}')
    (build/'.native-build.json').write_text('{}')
    # Stale flat outputs must not be selected instead of the native snapshot.
    (build/'web-index.json').write_text('{}')
    source = public if direct else build
    source = str(source if absolute else source.relative_to(root))
    result = subprocess.run(['sh', 'scripts/upload.sh', '--source', source, '--dry-run'],
                            cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    args = next(a for n, a in calls(project) if n == 'rsync')
    expected = str(public) if absolute else './'+str(public.relative_to(root))
    assert args[-2] == expected+'/'
    assert '--dry-run' in args


@pytest.mark.parametrize('partial_site', [False, True])
def test_explicit_native_root_never_uploads_private_or_stale_files(project, partial_site):
    configure(project, engine='python')
    root, _, _, env, _ = project
    build = root/'native'
    (build/'rivers').mkdir(parents=True)
    (build/'web-index.json').write_text('{}')
    (build/'.native-build.json').write_text('{}')
    if partial_site:
        (build/'site').mkdir()
    result = subprocess.run(['sh', 'scripts/upload.sh', '--source', 'native', '--dry-run'],
                            cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert not any(n == 'rsync' for n, _ in calls(project))


@pytest.mark.parametrize('layout', ['flat', 'native_root', 'native_site'])
def test_site_helper_targets_public_snapshot(project, layout):
    import sys
    root, _, source, env, _ = project
    shutil.copy2(ROOT/'scripts/build-regional-site.sh', root/'scripts/build-regional-site.sh')
    build = root/'output with spaces'
    public = build if layout == 'flat' else build/'site'
    public.mkdir(parents=True)
    (public/'manifest.json').write_text('{}')
    if layout != 'flat':
        (build/'.native-build.json').write_text('{}')
        (build/'manifest.json').write_text('private stale manifest')
    binaries = root/'.venv/bin'; binaries.mkdir(parents=True)
    program = f'#!{sys.executable}\n' + """import json, os, sys
from pathlib import Path
with Path(os.environ['CALL_LOG']).open('a') as out:
    out.write(json.dumps([Path(sys.argv[0]).name, sys.argv[1:]])+'\\n')
"""
    for name in ('python', 'riverfahrplan-catalogue'):
        path = binaries/name; path.write_text(program); path.chmod(0o755)
    selected = public if layout == 'native_site' else build
    result = subprocess.run(['bash', 'scripts/build-regional-site.sh', str(source), str(selected)],
                            cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    catalogue, web = calls(project)
    assert catalogue[1][catalogue[1].index('--manifest')+1] == str(public/'manifest.json')
    assert catalogue[1][catalogue[1].index('--output')+1] == str(public/'catalogue.geojson')
    assert web[1][-1] == str(public)
    if layout != 'flat':
        assert (build/'manifest.json').read_text() == 'private stale manifest'
