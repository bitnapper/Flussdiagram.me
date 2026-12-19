#!/usr/bin/env python3
"""Measure isolated builds through the Rust entry point."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from flussdiagramme.build_cache import file_digest
from flussdiagramme.cli import resolve_rust_command


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input',type=Path,action='append',required=True)
    parser.add_argument('--rust-command',type=Path)
    parser.add_argument('--runtime-config',type=Path,default=Path('config/native-runtime.json'))
    parser.add_argument('--native-cache-mib',default='auto')
    parser.add_argument('--jobs',default='auto')
    parser.add_argument('--runs',type=int,default=3)
    parser.add_argument('--work-dir',type=Path)
    selection=parser.add_mutually_exclusive_group()
    selection.add_argument('--wikidata-id',action='append')
    selection.add_argument('--full',action='store_true')
    parser.add_argument('--layout-preset',choices=['compact','wide','metro'],default='metro')
    args=parser.parse_args(argv)
    if args.runs<1:parser.error('--runs must be positive')
    if args.work_dir is None:
        args.work_dir=Path('build/benchmarks')/datetime.now(timezone.utc).strftime('native-%Y-%m-%dT%H-%M-%S.%fZ')
    identities=[] if args.full else args.wikidata_id or ['Q1644','Q701512','Q89992007']
    report=dict(schema_version=2,engine='rust',status='running',runs=[])
    created=False
    try:
        worker=resolve_rust_command(args.rust_command)
        inputs=[dict(path=str(p.resolve(strict=True)),sha256=file_digest(p)) for p in args.pbf_input]
        if len({i['path'] for i in inputs})!=len(inputs):raise ValueError('Duplicate PBF input')
        args.work_dir.mkdir(parents=True,exist_ok=False);created=True
        report.update(inputs=inputs,worker_sha256=file_digest(worker),river_ids=identities)
        if not args.runtime_config.is_file():
            args.runtime_config=args.work_dir/'runtime.json'
            subprocess.run([sys.executable,str(Path(__file__).with_name('create-native-runtime-config.py')),str(args.runtime_config)],check=True)
        runtime_hash=file_digest(args.runtime_config)
        for index in range(args.runs):
            output=args.work_dir.resolve()/f'run-{index+1:02d}'
            command=[sys.executable,'-m','flussdiagramme.regional_cli','--rust-command',str(worker),
                '--runtime-config',str(args.runtime_config.resolve()),'--output',str(output),
                '--jobs',args.jobs,'--native-cache-mib',args.native_cache_mib,'--layout-preset',args.layout_preset,'--fail-on-render-error']
            for item in inputs:command+=['--pbf-input',item['path']]
            for identity in identities:command+=['--wikidata-id',identity]
            started=time.monotonic()
            with (args.work_dir/f'run-{index+1:02d}.log').open('w') as log:
                subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
            finished=json.loads((output/'build-report.json').read_text())
            if not finished.get('completed'):raise ValueError('Native build did not complete')
            manifest_hash=file_digest(output/'site/manifest.json')
            if report['runs'] and manifest_hash!=report['runs'][0]['manifest_sha256']:raise ValueError('Selection changed between runs')
            report['runs'].append(dict(output=str(output),wall_seconds=time.monotonic()-started,manifest_sha256=manifest_hash))
            if any(file_digest(i['path'])!=i['sha256'] for i in inputs):raise ValueError('PBF input changed')
            if file_digest(args.runtime_config)!=runtime_hash:raise ValueError('Runtime configuration changed')
            if file_digest(worker)!=report['worker_sha256']:raise ValueError('Worker changed')
        report.update(status='complete',inputs_verified=True,
            median_wall_seconds=statistics.median(r['wall_seconds'] for r in report['runs']))
        return 0
    except (OSError,ValueError,subprocess.CalledProcessError) as error:
        report.update(status='failed',error=str(error));print(f'Fehler: {error}',file=sys.stderr)
        return 1
    finally:
        if created:(args.work_dir/'benchmark.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':raise SystemExit(main())
