#!/usr/bin/env python3
"""Functional acceptance of installed automatic selection; Python is test-only."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import zlib

from riverfahrplan.catalogue import catalogue_for_publication, filter_catalogue

ROOT = Path(__file__).resolve().parents[1]


def digest(b):
    return hashlib.sha256(b).hexdigest()


def pack(b):
    return dict(encoding='zlib+base64', sha256=digest(b),
                zlib_base64=base64.b64encode(zlib.compress(b, 9)).decode())


def hashes(root):
    return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in root.rglob('*')
            if p.is_file() and not p.name.startswith('.')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('worker', 'osmium', 'pbf', 'workdir', 'source-manifest', 'implementation-commit', 'reference-catalogue'):
        parser.add_argument('--'+key, required=True)
    args = parser.parse_args(); work = Path(args.workdir).resolve(); work.mkdir()
    prior_path = ROOT/'docs/migration-proofs/native-runtime-profile-20261021.json'
    prior = json.loads(prior_path.read_bytes()); pbf = Path(args.pbf).resolve()
    source = Path(args.reference_catalogue).resolve(); source_bytes = source.read_bytes()
    assert digest(source_bytes) == prior['public_files_sha256']['catalogue.geojson']
    assert digest(pbf.read_bytes()) == prior['input']['sha256'] and pbf.stat().st_size == prior['input']['bytes']
    catalogue = json.loads(source_bytes)
    catalogue['features'] = [f for f in catalogue['features'] if f['properties'].get('entity_kind') != 'waterbody']
    bbox = [10.36, 51.90, 10.48, 51.96]; excluded = ['Q258109', 'Q91891598']
    filtered = filter_catalogue(catalogue, bbox)
    identities = sorted(f['properties'].get('river_id') or f['properties']['wikidata_id'] for f in filtered['features'])
    identities = [i for i in identities if i not in excluded]
    assert identities and {i[0] for i in identities} == {'Q', 'R', 'W'}
    sources = json.loads(Path(args.source_manifest).read_bytes())
    install = work/'installed'; worker_source = Path(args.worker).resolve(); osmium = Path(args.osmium).resolve()
    subprocess.run(['sh', str(ROOT/'scripts/install-native-runtime.sh'), str(install), str(worker_source)], check=True)
    worker = install/'bin/riverfahrplan-catalogue-geometry'; worker_sha = digest(worker.read_bytes())
    assert worker_sha == digest(worker_source.read_bytes())
    osmium_sha = digest(osmium.read_bytes()); assets = install/'share/web'
    shutil.copytree(ROOT/'src/riverfahrplan/resources/web', assets)
    config = work/'runtime.json'; config.write_text(json.dumps(prior['runtime_config']))
    guards = work/'guards'; guards.mkdir(); marker = work/'python-called'
    for name in ('python', 'python3', 'python3.12'):
        p = guards/name; p.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); p.chmod(0o755)
    env = {**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}
    common = [str(worker), '--native-build', '--runtime-config', str(config), '--pbf-input', str(pbf),
              '--osmium-command', str(osmium), '--areas', '--waterbodies', '--website', '--web-assets', str(assets)]
    auto = ['--all-rivers', '--region-bbox', ','.join(map(str, bbox))]
    for identity in excluded: auto += ['--exclude-river-id', identity]
    explicit = [option for identity in identities for option in ('--river-id', identity)]
    proof = dict(schema_version=1, completed=False, implementation_commit=args.implementation_commit,
                 input=prior['input'], reference_acceptance=prior_path.name,
                 reference_catalogue_sha256=digest(source_bytes), region_bbox=bbox,
                 excluded_river_ids=excluded, python_reference_river_ids=identities,
                 source_test_blobs=sources, tracked_source_test_blobs_verified=len(sources),
                 worker_sha256=worker_sha, osmium_sha256=osmium_sha, runs=[],
                 scope='Installed native automatic selection versus independent Python spatial selection and explicit native builds. No general performance/RSS claim.')

    def verify():
        for name, sha in sources.items():
            b = (ROOT/name).read_bytes()
            assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest() == sha, name
        assert digest(pbf.read_bytes()) == prior['input']['sha256']
        assert digest(worker.read_bytes()) == worker_sha and digest(osmium.read_bytes()) == osmium_sha

    def save():
        (work/'proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2)+'\n')

    first_report = None; public = None; core = None
    for mode in ('fresh', 'explicit_reference', 'all_hits', 'repair_index'):
        verify(); output = work/('explicit' if mode == 'explicit_reference' else 'automatic')
        command = common+['--output', str(output)]+(explicit if mode == 'explicit_reference' else auto)
        if mode in ('all_hits', 'repair_index'): command += ['--incremental']
        plan_path = work/f'{mode}-plan.json'
        plan = subprocess.run(command+['--plan', str(plan_path)], cwd=install, env=env, capture_output=True, timeout=120)
        assert plan.returncode == 0, plan.stderr.decode()
        if mode != 'explicit_reference': assert json.loads(plan_path.read_bytes())['river_ids'] == []
        if mode == 'repair_index': (output/'site/web-index.json').write_text('damaged')
        print('starting '+mode, flush=True); started = time.perf_counter()
        run = subprocess.run(command, cwd=install, env=env, capture_output=True, timeout=900)
        seconds = time.perf_counter()-started
        (work/f'{mode}-report.json').write_bytes(run.stdout); (work/f'{mode}-stderr.log').write_bytes(run.stderr)
        assert run.returncode in (0, 2), run.stderr.decode()
        report = json.loads(run.stdout)
        assert report['completed'] and report == json.loads((output/'build-report.json').read_bytes())
        assert not marker.exists() and all(v == 0 for v in report['retained_after'].values())
        assert [r['river_id'] for r in report['rivers']] == identities
        files = hashes(output/'site')
        core_files = {k: v for k, v in files.items() if k.startswith(('rivers/', 'waterbodies/'))}
        if mode == 'fresh':
            first_report = report; public = files; core = core_files
            assert report['selection']['river_ids'] == identities
            actual = json.loads((output/'site/catalogue.geojson').read_bytes())
            rendered = {r['river_id'] for r in report['rivers'] if r['status'] == 'ok'}
            expected = catalogue_for_publication(catalogue, rendered, bbox)
            expected['features'] += [f for f in actual['features'] if f['properties'].get('entity_kind') == 'waterbody']
            bounds = [f['bbox'] for f in expected['features'] if f.get('bbox')]
            if bounds: expected['bbox'] = [min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds)]
            assert actual == expected
        else:
            assert core_files == core
            assert report['structural_qa'] == first_report['structural_qa']
            assert [(r['river_id'], r['status'], r.get('qa')) for r in report['rivers']] == [(r['river_id'], r['status'], r.get('qa')) for r in first_report['rivers']]
            if mode != 'explicit_reference':
                assert files == public
                assert report['cache']['reused'] == first_report['summary']['rendered']
                assert report['publication']['cache_status'] == ('reused' if mode == 'all_hits' else 'published')
        verify()
        proof['runs'].append(dict(mode=mode, exit_code=run.returncode, native_process_seconds=seconds,
                                 plan=pack(plan_path.read_bytes()), report=pack(run.stdout)))
        proof['public_site_files_sha256'] = public; proof['core_waterbody_files_sha256'] = core
        proof['completed'] = mode == 'repair_index'; save()
        print(f'accepted {mode}: {seconds:.3f}s, {len(identities)} selected, {len(files)} public files', flush=True)


if __name__ == '__main__':
    main()
