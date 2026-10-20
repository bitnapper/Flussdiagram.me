#!/usr/bin/env python3
"""Pinned functional acceptance; Python remains an independent test/reference tool.

Run with PYTHONPATH=src. --source-manifest maps tracked source/test paths to Git
blob SHA-1 values read from the tested GitHub tree. This is not a benchmark.
"""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import zlib

from riverfahrplan import connected_waterbodies as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.catalogue_tiles import write_web_catalogue
from riverfahrplan.manifest import build_manifest_python
from riverfahrplan.pbf import load_pbf_dataset

ROOT = Path(__file__).resolve().parents[1]
STATE = '.native-publication-state.json'


def sha(content):
    return hashlib.sha256(content).hexdigest()


def packed(content):
    return {'encoding': 'zlib+base64', 'sha256': sha(content),
            'zlib_base64': base64.b64encode(zlib.compress(content, 9)).decode()}


def unpack(record):
    content = zlib.decompress(base64.b64decode(record['zlib_base64']))
    assert sha(content) == record['sha256']
    return json.loads(content)


def files(root):
    return {p.relative_to(root).as_posix(): sha(p.read_bytes())
            for p in sorted(root.rglob('*')) if p.is_file() and p.name != STATE}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('worker', 'osmium', 'pbf', 'workdir', 'source-manifest', 'implementation-commit'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument("--website", action="store_true", help="Accept the complete website as well as global data")
    args = parser.parse_args()
    source_manifest = json.loads(Path(args.source_manifest).read_text())
    previous = json.loads((ROOT/'docs/migration-proofs/native-river-waterbodies-20261020.json').read_text())
    work = Path(args.workdir).resolve(); work.mkdir()
    pbf = Path(args.pbf).resolve(); worker = Path(args.worker).resolve()
    osmium = Path(args.osmium).resolve()
    identities = previous['selection']['river_ids']
    spec = importlib.util.spec_from_file_location('prepare_native_acceptance', ROOT/'scripts/prepare-native-river-build.py')
    prepare = importlib.util.module_from_spec(spec); spec.loader.exec_module(prepare)
    output = work/'output'
    plan = prepare.plan([pbf], identities, output, osmium_command=str(osmium),
                        areas=True, waterbodies=True, publication=True, website=args.website)
    worker_sha = sha(worker.read_bytes()); osmium_sha = sha(osmium.read_bytes())
    assert pbf.stat().st_size == previous['input']['bytes']
    assert sha(pbf.read_bytes()) == previous['input']['sha256']

    def sources():
        for path, expected in source_manifest.items():
            content = (ROOT/path).read_bytes()
            assert hashlib.sha1(b'blob '+str(len(content)).encode()+b'\0'+content).hexdigest() == expected, path
        assert sha(worker.read_bytes()) == worker_sha
        assert sha(osmium.read_bytes()) == osmium_sha
        assert sha(pbf.read_bytes()) == previous['input']['sha256']

    guards = work/'guards'; guards.mkdir(); marker = work/'python-called'
    for name in ('python', 'python3', 'python3.12'):
        guard = guards/name; guard.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n'); guard.chmod(0o755)
    proof = {'schema_version': 1, 'completed': False, 'implementation_commit': args.implementation_commit,
             'input': previous['input'], 'selection': previous['selection'], 'worker_sha256': worker_sha,
             'osmium_sha256': osmium_sha, 'tracked_source_test_blobs_verified': len(source_manifest),
             'source_test_blobs': source_manifest, 'runs': [],
             'website': args.website,
             'scope': 'Functional data/website publication and cache acceptance; no full-region performance/RSS claim.',
             'reference_scope': 'Core payloads copied into canonical paths; Python independently builds manifest, full catalogue, standing-water publication, browser index and tiles, plus resources, object index, SEO pages and sitemaps when --website is enabled. Previous acceptance additionally binds 64 core JSON/GeoJSON and 361 standing-water files; core SVGs intentionally switch to embedded mode.'}
    proof_path = work/'proof.json'

    def save():
        proof_path.write_text(json.dumps(proof, ensure_ascii=False, indent=2)+'\n')

    public = None
    for phase in ('fresh', 'all_hits', 'repair_html' if args.website else 'repair_index'):
        if phase != 'fresh': plan['incremental'] = True
        if phase == 'repair_index': (output/'site/web-index.json').write_text('damaged')
        if phase == 'repair_html': (output/'site/rivers'/f'{identities[0]}.html').write_text('damaged')
        sources(); content = json.dumps(plan, ensure_ascii=False).encode()
        (work/f'{phase}-plan.json').write_bytes(content)
        print('starting '+phase, flush=True); started = time.perf_counter()
        run = subprocess.run([str(worker), '--build-rivers'], input=content, capture_output=True,
                             env={**os.environ, 'PATH': str(guards), 'PYTHONPATH': '/nonexistent'}, timeout=900)
        seconds = time.perf_counter()-started
        (work/f'{phase}-report.json').write_bytes(run.stdout)
        (work/f'{phase}-stderr.log').write_bytes(run.stderr)
        assert run.returncode == 0, run.stderr.decode()
        report = json.loads(run.stdout)
        assert report == json.loads((output/'build-report.json').read_bytes())
        assert report['completed'] and not marker.exists()
        assert all(v == 0 for v in report['retained_after'].values())
        assert sum(row['status'] == 'ok' for row in report['rivers']) == 32
        assert report['waterbodies']['count'] == 120
        assert report['publication']['catalogue_features'] == 12205
        baseline_report = unpack(previous['runs'][1]['report'])
        assert report['structural_qa'] == baseline_report['structural_qa']
        assert {r['river_id']: r['qa'] for r in report['rivers']} == {r['river_id']: r['qa'] for r in baseline_report['rivers']}
        stable_core = {p: h for p, h in previous['core_public_files_sha256'].items() if not p.endswith('.svg')}
        for p, expected in stable_core.items(): assert sha((output/p).read_bytes()) == expected, p
        for p, expected in previous['waterbody_files_sha256'].items():
            assert sha((output/'waterbodies'/p).read_bytes()) == expected, p
        actual = files(output/'site')
        if args.website:
            data_proof = json.loads((ROOT/'docs/migration-proofs/native-global-publication-20261020.json').read_text())
            for path, expected in data_proof['public_site_files_sha256'].items():
                assert actual[path] == expected, path
            assert report['publication']['website']['object_shards'] == 256
        if public is None: public = actual
        else: assert actual == public
        for ack in report['publication']['files']:
            body = (output/ack['path']).read_bytes()
            assert len(body) == ack['bytes'] and sha(body) == ack['sha256']
        if phase != 'fresh':
            assert report['cache']['reused'] == 32 and report['batches'] == []
            assert report['waterbodies']['cache_status'] == 'reused'
        assert report['publication']['cache_status'] == ('reused' if phase == 'all_hits' else 'published')
        sources()
        proof['runs'].append({'mode': phase, 'native_process_seconds': seconds, 'exit_code': run.returncode,
                              'plan': packed(content), 'report': packed(run.stdout),
                              'public_site_files_identical': True, 'stable_core_files_identical': len(stable_core),
                              'previous_waterbody_files_identical': len(previous['waterbody_files_sha256']),
                              'model_and_structural_qa_identical': True, 'all_retained_cleared': True})
        proof['public_site_files_sha256'] = public; save()
        print(f'accepted {phase}: {seconds:.3f}s, {len(actual)} files', flush=True)

    print('starting independent Python reference', flush=True); sources()
    reference = work/'reference'; reference.mkdir(); directories = []
    for identity in sorted(identities):
        directory = reference/'rivers'/identity; directory.mkdir(parents=True)
        for old, new in [('river.json', 'river.json'), ('river.svg', f'{identity}.svg'),
                         ('river.geojson', f'{identity}.geojson')]:
            shutil.copyfile(output/'rivers'/identity/old, directory/new)
        directories.append(directory)
    manifest = build_manifest_python(directories, reference)
    dataset = load_pbf_dataset(pbf, str(osmium), plan['filters'])
    print('Python PBF imported', flush=True)
    catalogue = build_catalogue(dataset, set(identities))
    prepared = water.prepare_waterbodies_python(dataset, catalogue, set(identities))
    water._publish_prepared_waterbodies_reference(prepared, catalogue, manifest, reference)
    for name, value in [('manifest.json', manifest), ('catalogue.geojson', catalogue)]:
        (reference/name).write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'))+'\n')
    print('Python manifest/catalogue/waterbodies published', flush=True)
    write_web_catalogue(catalogue, manifest, reference)
    if args.website:
        from riverfahrplan.web_assets import prepare_web_site
        from riverfahrplan.resources import default_web_dir
        prepare_web_site(default_web_dir(), reference)
    expected = files(reference)
    differences = sorted(p for p in set(expected)|set(public) if expected.get(p) != public.get(p))
    assert not differences, differences
    sources(); proof['independent_python_reference_files_sha256'] = expected
    proof['completed'] = True; save()
    print(f'accepted independent Python reference: {len(expected)} identical files', flush=True)


if __name__ == '__main__':
    main()
