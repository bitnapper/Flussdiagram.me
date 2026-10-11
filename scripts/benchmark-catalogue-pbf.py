#!/usr/bin/env python3
"""Compare complete PBF import and catalogue export, with independent Python reference."""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import time
import unicodedata

import riverfahrplan
from riverfahrplan.build_cache import file_digest, generator_digest
from riverfahrplan.catalogue import write_catalogue
from riverfahrplan.catalogue_rust import unicode_name_contract, write_pbf_rust_catalogue
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input',type=Path,action='append',required=True)
    parser.add_argument('--osmium-command',default='osmium')
    parser.add_argument('--rust-command',type=Path,required=True)
    parser.add_argument('--rust-timeout',type=float,default=1800)
    parser.add_argument('--runs',type=int,default=3)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.runs < 1: parser.error('--runs must be positive')
    if args.output.exists(): parser.error('report already exists; choose a new path')
    report={'schema_version':1,'status':'running','mode':'pbf-import-export',
        'python':platform.python_version(),'platform':platform.platform(),
        'unicode_version':unicodedata.unidata_version,'runs':[]}
    def save():
        args.output.parent.mkdir(parents=True,exist_ok=True)
        temporary=args.output.with_name(args.output.name+'.tmp')
        temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        temporary.replace(args.output)
    try:
        if Path(riverfahrplan.__file__).resolve() != (Path(__file__).resolve().parents[1]/'src/riverfahrplan/__init__.py').resolve():
            raise ValueError("install this checkout with pip install -e '.[dev]'")
        paths=[p.resolve(strict=True) for p in args.pbf_input]
        binary=args.rust_command.resolve(strict=True)
        report['inputs']=[{'path':str(p),'sha256':file_digest(p)} for p in paths]
        report['rust']={'path':str(binary),'sha256':file_digest(binary)}
        report['generator_sha256']=generator_digest()
        report['options']={'runs':args.runs,'rust_timeout':args.rust_timeout,
            'osmium_command':args.osmium_command,'pbf_filter_expressions':list(REGIONAL_FILTER_EXPRESSIONS),
            'comparison':'canonical_json','includes_input_load':True}
        started=time.perf_counter()
        unicode_name_contract()
        report['unicode_configuration_seconds']=time.perf_counter()-started
        save()
        expected=None
        expected_counts=None
        for run in range(1,args.runs+1):
            for backend in (('python','rust') if run%2 else ('rust','python')):
                print(f'PBF-Import und Katalog {run}/{args.runs}: {backend} …',flush=True)
                gc.collect()  # Outside measurement; no previous reference dataset retained.
                with tempfile.TemporaryDirectory(dir=args.output.parent,prefix='catalogue-pbf-benchmark-') as folder:
                    path=Path(folder)/'catalogue.geojson'
                    phases={}
                    started=time.perf_counter()
                    if backend=='python':
                        dataset=OsmDataset()
                        for source in paths:
                            dataset.merge_dataset(load_pbf_dataset(source,args.osmium_command,REGIONAL_FILTER_EXPRESSIONS))
                        phases['pbf_import_seconds']=time.perf_counter()-started
                        counts={'nodes':len(dataset.nodes),'ways':len(dataset.ways),'relations':len(dataset.relations)}
                        _,catalogue=write_catalogue(dataset,path,phase_times=phases)
                        features=len(catalogue['features'])
                        del catalogue,dataset
                    else:
                        result=write_pbf_rust_catalogue(paths,path,command=binary,
                            osmium_command=args.osmium_command,timeout=args.rust_timeout,phase_times=phases)
                        counts=result['dataset_counts'];features=result['features']
                    elapsed=time.perf_counter()-started
                    if not features: raise ValueError('no catalogue waterways; measurement is not useful')
                    output=json.loads(path.read_text())
                    canonical=json.dumps(output,sort_keys=True,ensure_ascii=False,
                        separators=(',',':'),allow_nan=False).encode()
                    digest=hashlib.sha256(canonical).hexdigest()
                    del output,canonical
                    report['runs'].append({'run':run,'backend':backend,'seconds':elapsed,
                        'phase_seconds':phases,'dataset_counts':counts,'features':features,
                        'bytes':path.stat().st_size,'sha256':file_digest(path),'canonical_sha256':digest})
                    save()
                    if expected is None: expected,expected_counts=digest,counts
                    elif digest!=expected or counts!=expected_counts:
                        raise ValueError(f'{backend}: catalogue output or imported object counts differ')
        if any(file_digest(Path(i['path']))!=i['sha256'] for i in report['inputs']):
            raise ValueError('input changed during measurement')
        if file_digest(binary)!=report['rust']['sha256'] or generator_digest()!=report['generator_sha256']:
            raise ValueError('code or Rust binary changed during measurement')
        report['median_seconds']={b:statistics.median(r['seconds'] for r in report['runs'] if r['backend']==b) for b in ('python','rust')}
        report['median_phase_seconds']={}
        for backend in ('python','rust'):
            runs=[r['phase_seconds'] for r in report['runs'] if r['backend']==backend]
            keys=set.intersection(*(set(r) for r in runs))
            report['median_phase_seconds'][backend]={k:statistics.median(r[k] for r in runs) for k in sorted(keys)}
        report.update(status='complete',inputs_verified=True)
        save()
        print(f'Bericht: {args.output}; identische Kataloge und Objektzahlen',flush=True)
        return 0
    except (OSError,ValueError,KeyboardInterrupt) as error:
        report.update(status='failed',error=str(error) or 'interrupted');save()
        print(f'Fehler: {error}; Bericht: {args.output}',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
