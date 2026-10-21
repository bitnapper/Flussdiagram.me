#!/usr/bin/env python3
"""Installed regional CLI acceptance; Python prepares reference evidence only."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib

from riverfahrplan.build_cache import DatasetFingerprints
from riverfahrplan.build_deferrals import BuildDeferrals
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.worker_session import RustWorkerSession

ROOT = Path(__file__).resolve().parents[1]


def sha(b): return hashlib.sha256(b).hexdigest()


def pack(b):
    return dict(encoding='zlib+base64', sha256=sha(b), zlib_base64=base64.b64encode(zlib.compress(b, 9)).decode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('worker', 'osmium', 'pbf', 'workdir', 'source-manifest', 'implementation-commit'):
        parser.add_argument('--'+key, required=True)
    args = parser.parse_args(); work = Path(args.workdir).resolve(); work.mkdir()
    old = json.loads((ROOT/'docs/migration-proofs/native-regional-selection-20261021.json').read_bytes())
    runtime = json.loads((ROOT/'docs/migration-proofs/native-runtime-profile-20261021.json').read_bytes())['runtime_config']
    sources = json.loads(Path(args.source_manifest).read_bytes()); pbf = Path(args.pbf).resolve()
    assert sha(pbf.read_bytes()) == old['input']['sha256'] and pbf.stat().st_size == old['input']['bytes']
    source_worker = Path(args.worker).resolve(); osmium = Path(args.osmium).resolve()
    install = work/'installed'
    subprocess.run(['sh', str(ROOT/'scripts/install-native-runtime.sh'), str(install), str(source_worker)], check=True)
    worker = install/'bin/riverfahrplan-catalogue-geometry'; worker_sha = sha(worker.read_bytes()); osmium_sha = sha(osmium.read_bytes())
    wheels = work/'wheels'; package = work/'python-package'
    setup = subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '--wheel-dir', str(wheels), str(ROOT)], capture_output=True)
    assert setup.returncode == 0, setup.stderr.decode()
    wheel, = wheels.glob('*.whl')
    setup = subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-deps', '--target', str(package), str(wheel)], capture_output=True)
    assert setup.returncode == 0, setup.stderr.decode()
    for path in (ROOT/'src/riverfahrplan').rglob('*.py'):
        assert path.read_bytes() == (package/path.relative_to(ROOT/'src')).read_bytes()
    output = work/'dist-native'; identity = 'Q258109'
    # Independent Python canonical fingerprint over one exported review subset.
    # The production build never uses this export or the Python model pipeline.
    with RustWorkerSession(str(worker), cache_limit_bytes=6*1024**3) as session:
        region = RetainedRegionalIndex(OsmDataset(), session, [pbf], str(osmium), owns_dataset=True, native_preparation=True)
        try:
            subset = region.export_records(region.select_for(identity))
            fingerprint = DatasetFingerprints().signature(subset, {}, {'review_schema': 1})
        finally:
            region.close()
    baseline = BuildDeferrals(output); baseline.result(identity, identity, fingerprint); baseline.save()
    before = baseline.path.read_bytes(); config = work/'runtime.json'; config.write_text(json.dumps(runtime))
    guards = work/'guards'; guards.mkdir(); marker = work/'unexpected-python'
    for name in ('python', 'python3', 'python3.12'):
        p = guards/name; p.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); p.chmod(0o755)
    env = {**os.environ, 'PATH': str(guards), 'PYTHONPATH': str(package)}
    ids = sorted([*old['python_reference_river_ids'], identity])
    command = [sys.executable, '-m', 'riverfahrplan.regional', '--build-engine', 'rust',
               '--rust-command', str(worker), '--runtime-config', str(config), '--pbf-input', str(pbf),
               '--osmium-command', str(osmium), '--output', str(output), '--jobs', 'auto',
               '--native-cache-mib', '6144', '--layout-preset', 'metro',
               '--region-bbox', ','.join(map(str, old['region_bbox'])), '--fail-on-render-error']
    for river in ids: command += ['--wikidata-id', river]
    proof = dict(schema_version=1, completed=False, implementation_commit=args.implementation_commit,
                 input=old['input'], reference_acceptance='native-regional-selection-20261021.json',
                 river_ids=ids, review_river_id=identity, python_review_fingerprint=fingerprint,
                 worker_sha256=worker_sha, osmium_sha256=osmium_sha, wheel_sha256=sha(wheel.read_bytes()),
                 source_test_blobs=sources, tracked_source_test_blobs_verified=len(sources), runs=[],
                 scope='Installed Python CLI delegates PBF/model/publication/review to Rust; Python fingerprint reference, native cache and recovery. No general performance/RSS claim.')

    def verify():
        for path, digest in sources.items():
            b = (ROOT/path).read_bytes()
            assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest() == digest, path
        assert sha(pbf.read_bytes()) == old['input']['sha256']
        assert sha(worker.read_bytes()) == worker_sha and sha(osmium.read_bytes()) == osmium_sha

    for mode in ('fresh', 'all_hits', 'review_required', 'repair_index', 'after_cleanup'):
        verify()
        if mode == 'review_required':
            changed = json.loads(before); changed['rivers'][identity]['data_fingerprint'] = '0'*64
            baseline.path.write_text(json.dumps(changed)); before = baseline.path.read_bytes()
        if mode == 'repair_index': (output/'site/web-index.json').write_text('damaged')
        if mode == 'after_cleanup': shutil.rmtree(output)
        argv = command+(['--incremental'] if mode in ('all_hits', 'review_required', 'repair_index') else [])
        print('starting '+mode, flush=True); started = time.perf_counter()
        run = subprocess.run(argv, cwd=install, env=env, capture_output=True, timeout=900)
        seconds = time.perf_counter()-started
        (work/f'{mode}-stdout.log').write_bytes(run.stdout); (work/f'{mode}-stderr.log').write_bytes(run.stderr)
        assert run.returncode == 0, run.stderr.decode()
        report_bytes = (output/'build-report.json').read_bytes(); report = json.loads(report_bytes)
        assert report['completed'] and report['summary']['rendered_rivers'] == 27 and report['summary']['failed_rivers'] == 0
        row, = [r for r in report['rivers'] if r['river_id'] == identity]
        assert row['status'] == ('deferred' if mode in ('fresh', 'all_hits') else 'review_required')
        assert row['review']['current_data_fingerprint'] == fingerprint and not row['review']['baseline_created']
        assert baseline.path.read_bytes() == before and not marker.exists()
        assert all(n == 0 for n in report['retained_after'].values())
        assert 1 <= report['workers'] <= 4 and report['job_limits']['mode'] == 'auto'
        if mode in ('all_hits', 'review_required', 'repair_index'):
            assert report['cache']['reused'] == 27 and report['batches'] == []
        files = {p.relative_to(output/'site').as_posix(): sha(p.read_bytes()) for p in (output/'site').rglob('*') if p.is_file() and not p.name.startswith('.')}
        assert files == old['public_site_files_sha256']
        verify(); proof['runs'].append(dict(mode=mode, exit_code=0, cli_process_seconds=seconds,
                                           report=pack(report_bytes), review_state=pack(before)))
        proof['public_site_files_sha256'] = files; proof['completed'] = mode == 'after_cleanup'
        (work/'proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2)+'\n')
        print(f'accepted {mode}: {seconds:.3f}s, {len(files)} byte-identical public files', flush=True)


if __name__ == '__main__': main()
