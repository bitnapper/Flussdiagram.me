#!/usr/bin/env python3
"""Compare optional Rust catalogue geometry with Python, including transport."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys
import time
import tempfile

import riverfahrplan
from riverfahrplan.build_cache import file_digest, generator_digest
from riverfahrplan.catalogue import build_catalogue, write_catalogue
from riverfahrplan.catalogue_rust import write_rust_catalogue, write_raw_rust_catalogue
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--osm-input', type=Path, action='append', default=[])
    parser.add_argument('--pbf-input', type=Path, action='append', default=[])
    parser.add_argument('--osmium-command', default='osmium')
    parser.add_argument('--rust-command', type=Path, required=True)
    parser.add_argument('--rust-timeout', type=float, default=300)
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--mode', choices=['geometry', 'export', 'raw-export'], default='geometry',
                        help='export: grouped input; raw-export: Rust grouping and metadata from raw records')
    parser.add_argument('--output', type=Path, required=True, help='new local JSON report')
    args = parser.parse_args(argv)
    if not args.osm_input and not args.pbf_input:
        parser.error('provide --osm-input or --pbf-input')
    if args.runs < 1:
        parser.error('--runs must be positive')
    if args.output.exists():
        parser.error('report already exists; choose a new path')
    report = {'schema_version':1, 'status':'running', 'python':platform.python_version(),
              'platform':platform.platform(), 'runs':[]}

    def save():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_name(args.output.name+'.tmp')
        temporary.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
        temporary.replace(args.output)

    try:
        if Path(riverfahrplan.__file__).resolve() != (
                Path(__file__).resolve().parents[1]/'src/riverfahrplan/__init__.py').resolve():
            raise ValueError("install this checkout with pip install -e '.[dev]'")
        files = [p.resolve(strict=True) for p in [*args.osm_input, *args.pbf_input]]
        binary = args.rust_command.resolve(strict=True)
        report['inputs'] = [{'path':str(p), 'sha256':file_digest(p)} for p in files]
        report['rust'] = {'path':str(binary), 'sha256':file_digest(binary)}
        report['generator_sha256'] = generator_digest()
        report['options'] = {'runs':args.runs, 'rust_timeout':args.rust_timeout,
                             'mode':args.mode,
                             'comparison':('canonical_json' if args.mode != 'geometry' else 'bytes'),
                             'osmium_command':args.osmium_command,
                             'pbf_filter_expressions':list(REGIONAL_FILTER_EXPRESSIONS)}
        save()
        print('Eingaben einmalig laden; diese Zeit gehört nicht zum Backendvergleich …', flush=True)
        started = time.perf_counter()
        dataset = OsmDataset()
        for path in args.osm_input:
            dataset.merge_json(json.loads(path.read_text()))
        for path in args.pbf_input:
            dataset.merge_dataset(load_pbf_dataset(path, args.osmium_command,
                                                  REGIONAL_FILTER_EXPRESSIONS))
        report['input_load_seconds'] = time.perf_counter()-started
        report['dataset_counts'] = {'nodes':len(dataset.nodes), 'ways':len(dataset.ways),
                                    'relations':len(dataset.relations)}
        expected = None
        for run in range(1, args.runs+1):
            # Alternate order to reduce systematic cache/order bias.
            for backend in (('python','rust') if run % 2 else ('rust','python')):
                print(f'Katalog {run}/{args.runs}: {backend}', flush=True)
                if args.mode != 'geometry':
                    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix='catalogue-export-') as folder:
                        path = Path(folder)/'catalogue.geojson'
                        phases = {}
                        started = time.perf_counter()
                        if backend == 'python':
                            _, output = write_catalogue(dataset, path, phase_times=phases)
                            count = len(output['features'])
                            del output
                        else:
                            export = write_raw_rust_catalogue if args.mode == 'raw-export' else write_rust_catalogue
                            count = export(dataset, path, command=binary,
                                                        timeout=args.rust_timeout, phase_times=phases)['features']
                        elapsed = time.perf_counter()-started
                        if not count:
                            raise ValueError('no catalogue waterways; measurement is not useful')
                        # Verification is deliberately outside the measured file export.
                        output = json.loads(path.read_text())
                        canonical = json.dumps(output, sort_keys=True, ensure_ascii=False,
                                               separators=(',', ':'), allow_nan=False).encode()
                        digest = hashlib.sha256(canonical).hexdigest()
                        report['runs'].append({'run':run, 'backend':backend, 'seconds':elapsed,
                            'phase_seconds':phases,
                            'canonical_sha256':digest, 'sha256':file_digest(path),
                            'bytes':path.stat().st_size, 'features':count})
                        del output, canonical
                    save()
                    if expected is None:
                        expected = digest
                    elif digest != expected:
                        raise ValueError(f'{backend}: catalogue output differs')
                    continue
                started = time.perf_counter()
                catalogue = build_catalogue(dataset, geometry_backend=backend,
                    rust_command=binary, rust_timeout=args.rust_timeout)
                if not catalogue['features']:
                    raise ValueError('no catalogue waterways; measurement is not useful')
                built = time.perf_counter()
                encoded = (json.dumps(catalogue, ensure_ascii=False,
                            separators=(',', ':'), allow_nan=False)+'\n').encode()
                finished = time.perf_counter()
                digest = hashlib.sha256(encoded).hexdigest()
                report['runs'].append({'run':run, 'backend':backend,
                    'build_seconds':built-started, 'serialization_seconds':finished-built,
                    'seconds':finished-started, 'sha256':digest,
                    'bytes':len(encoded), 'features':len(catalogue['features'])})
                del catalogue, encoded
                save()
                if expected is None:
                    expected = digest
                elif digest != expected:
                    raise ValueError(f'{backend}: catalogue output differs')
        for info in report['inputs']:
            if file_digest(Path(info['path'])) != info['sha256']:
                raise ValueError('input changed during measurement')
        if (file_digest(binary) != report['rust']['sha256']
                or generator_digest() != report['generator_sha256']):
            raise ValueError('code or Rust binary changed during measurement')
        report['median_seconds'] = {backend:statistics.median(
            r['seconds'] for r in report['runs'] if r['backend'] == backend)
            for backend in ('python','rust')}
        if args.mode != 'geometry':
            report['median_phase_seconds'] = {}
            for backend in ('python', 'rust'):
                runs = [r['phase_seconds'] for r in report['runs'] if r['backend'] == backend]
                keys = set.intersection(*(set(r) for r in runs))
                report['median_phase_seconds'][backend] = {
                    key:statistics.median(r[key] for r in runs) for key in sorted(keys)}
        report['status'] = 'complete'
        report['inputs_verified'] = True
        save()
        print(f'Bericht: {args.output}; identische Katalogausgaben', flush=True)
        return 0
    except (OSError, ValueError, KeyboardInterrupt) as error:
        report.update(status='failed', error=str(error) or 'interrupted')
        save()
        print(f'Fehler: {error}; Bericht: {args.output}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
