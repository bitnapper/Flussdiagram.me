#!/usr/bin/env python3
"""Functional installed-entry acceptance against the pinned global data proof.

Python orchestrates tests only. Both native plan preparation and native builds
run with guarded PATH/PYTHONPATH from an unrelated installed working directory.
"""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import shutil
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]


def digest(content): return hashlib.sha256(content).hexdigest()


def pack(content):
    return dict(encoding='zlib+base64', sha256=digest(content),
                zlib_base64=base64.b64encode(zlib.compress(content, 9)).decode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('worker', 'osmium', 'pbf', 'workdir', 'source-manifest', 'implementation-commit'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument("--website", action="store_true")
    args = parser.parse_args(); work = Path(args.workdir).resolve(); work.mkdir()
    previous = json.loads((ROOT/'docs/migration-proofs/native-global-publication-20261020.json').read_text())
    sources = json.loads(Path(args.source_manifest).read_text())
    pbf = Path(args.pbf).resolve(); source_worker = Path(args.worker).resolve(); osmium = Path(args.osmium).resolve()
    assert pbf.stat().st_size == previous['input']['bytes'] and digest(pbf.read_bytes()) == previous['input']['sha256']
    install = work/'installed'
    subprocess.run(['sh', str(ROOT/'scripts/install-native-runtime.sh'), str(install), str(source_worker)], check=True)
    worker = install/'bin/flussdiagramme-catalogue-geometry'; worker_sha = digest(worker.read_bytes())
    assert worker_sha == digest(source_worker.read_bytes())
    osmium_sha = digest(osmium.read_bytes())
    spec = importlib.util.spec_from_file_location('native_acceptance_reference', ROOT/'scripts/prepare-native-river-build.py')
    prepare = importlib.util.module_from_spec(spec); spec.loader.exec_module(prepare)
    identities = previous['selection']['river_ids']; output = work/'output'
    assets = install/'share/flussdiagramme/web'
    if args.website:
        shutil.copytree(ROOT/'src/flussdiagramme/resources/web', assets)
    expected_plan = prepare.plan([pbf], identities, output, osmium_command=str(osmium), areas=True, waterbodies=True, publication=True, website=args.website, web_assets=assets if args.website else None)
    if expected_plan.get('website') is None: expected_plan.pop('website', None)
    reference_name = 'native-website-finalization-20261020.json' if args.website else 'native-global-publication-20261020.json'
    reference = json.loads((ROOT/'docs/migration-proofs'/reference_name).read_text())
    model = expected_plan['model_configuration']; geod = model['start']['geodesic_runtime']
    runtime = dict(schema_version=1, geos_library=model['features']['geos_library'], geos_version=model['features']['geos_version'], proj_library=geod['library'], proj_version=geod['version'])
    config = work/'runtime.json'; config.write_text(json.dumps(runtime))
    guards = work/'guards'; guards.mkdir(); marker = work/'python-called'
    for name in ('python', 'python3', 'python3.12'):
        path = guards/name; path.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); path.chmod(0o755)
    environment = {**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}
    command = [str(worker), '--native-build', '--runtime-config', str(config), '--pbf-input', str(pbf),
               '--osmium-command', str(osmium), '--output', str(output), '--areas', '--waterbodies', '--publication']
    for identity in identities: command += ['--river-id', identity]
    if args.website: command += ['--website', '--web-assets', str(assets)]
    proof = dict(schema_version=1, completed=False, implementation_commit=args.implementation_commit,
                 input=previous['input'], selection=previous['selection'], worker_sha256=worker_sha,
                 osmium_sha256=osmium_sha, tracked_source_test_blobs=len(sources), source_test_blobs=sources,
                 reference_acceptance=reference_name, runtime_config=runtime, runs=[],
                 scope='Installed native preparation/execution, pinned publication-file parity, cache and repair. No full-region performance/RSS claim.')
    old = zlib.decompress(base64.b64decode(previous['runs'][0]['report']['zlib_base64']))
    assert digest(old) == previous['runs'][0]['report']['sha256']; baseline = json.loads(old)

    def verify():
        for path, sha in sources.items():
            content = (ROOT/path).read_bytes()
            assert hashlib.sha1(b'blob '+str(len(content)).encode()+b'\0'+content).hexdigest() == sha, path
        assert digest(worker.read_bytes()) == worker_sha and digest(osmium.read_bytes()) == osmium_sha
        assert digest(pbf.read_bytes()) == previous['input']['sha256']

    for phase in ('fresh', 'all_hits', 'repair_index'):
        verify(); invocation = command + (['--incremental'] if phase != 'fresh' else [])
        expected_plan['incremental'] = phase != 'fresh'
        path = work/f'{phase}-plan.json'
        plan = subprocess.run(invocation+['--plan', str(path)], capture_output=True, env=environment, cwd=install, timeout=120)
        assert plan.returncode == 0, plan.stderr.decode()
        assert json.loads(path.read_bytes()) == json.loads(json.dumps(expected_plan))
        if phase == 'repair_index': (output/'site/web-index.json').write_text('damaged')
        print('starting '+phase, flush=True); started = time.perf_counter()
        run = subprocess.run(invocation, capture_output=True, env=environment, cwd=install, timeout=900)
        seconds = time.perf_counter()-started
        (work/f'{phase}-report.json').write_bytes(run.stdout); (work/f'{phase}-stderr.log').write_bytes(run.stderr)
        assert run.returncode == 0, run.stderr.decode()
        report = json.loads(run.stdout)
        assert report == json.loads((output/'build-report.json').read_bytes()) and report['completed']
        assert not marker.exists() and all(n == 0 for n in report['retained_after'].values())
        assert report['structural_qa'] == baseline['structural_qa']
        assert {r['river_id']:r['qa'] for r in report['rivers']} == {r['river_id']:r['qa'] for r in baseline['rivers']}
        actual = {p.relative_to(output/'site').as_posix():digest(p.read_bytes()) for p in (output/'site').rglob('*') if p.is_file() and p.name != '.native-publication-state.json'}
        assert actual == reference['public_site_files_sha256']
        if phase != 'fresh': assert report['cache']['reused'] == 32 and report['batches'] == []
        assert report['publication']['cache_status'] == ('reused' if phase == 'all_hits' else 'published')
        verify(); proof['runs'].append(dict(mode=phase, exit_code=0, native_process_seconds=seconds,
                      plan=pack(path.read_bytes()), report=pack(run.stdout), plan_equals_python_reference=True,
                      all_public_files_equal_previous_acceptance=True, all_retained_cleared=True))
        proof['public_files_sha256'] = actual
        proof['completed'] = phase == 'repair_index'
        (work/'proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2)+'\n')
        print(f'accepted {phase}: {seconds:.3f}s, {len(actual)} identical files', flush=True)


if __name__ == '__main__': main()
