#!/usr/bin/env python3
"""Compare complete PBF import and catalogue export, with independent Python reference."""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import platform
import os
import signal
import subprocess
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


def run_backend(backend, paths, path, binary, osmium_command, rust_timeout):
    """Keep validation outside both timing and the measured process tree."""
    phases={}
    started=time.perf_counter()
    if backend=='python':
        dataset=OsmDataset()
        for source in paths:
            dataset.merge_dataset(load_pbf_dataset(source,osmium_command,REGIONAL_FILTER_EXPRESSIONS))
        phases['pbf_import_seconds']=time.perf_counter()-started
        counts={'nodes':len(dataset.nodes),'ways':len(dataset.ways),'relations':len(dataset.relations)}
        _,catalogue=write_catalogue(dataset,path,phase_times=phases)
        features=len(catalogue['features'])
        del catalogue,dataset
    else:
        result=write_pbf_rust_catalogue(paths,path,command=binary,
            osmium_command=osmium_command,timeout=rust_timeout,phase_times=phases)
        counts=result['dataset_counts'];features=result['features']
    return {'seconds':time.perf_counter()-started,'phase_seconds':phases,
            'dataset_counts':counts,'features':features}


def process_tree_rss(root_pid, proc=Path('/proc')):
    """Linux snapshot, summed resident bytes; shared pages can be counted twice."""
    records={}
    page_size=os.sysconf('SC_PAGE_SIZE')
    for folder in proc.iterdir():
        if not folder.name.isdecimal(): continue
        try:
            fields=(folder/'stat').read_text().rsplit(')',1)[1].split()
            ppid=int(fields[1])
            rss=int((folder/'statm').read_text().split()[1])*page_size
            records[int(folder.name)]=(ppid,rss)
        except (FileNotFoundError,ProcessLookupError,PermissionError):
            continue  # A short-lived child exited between reads.
    included={root_pid} if root_pid in records else set()
    while True:
        children={pid for pid,(ppid,_) in records.items() if ppid in included}
        additions=children-included
        if not additions: break
        included.update(additions)
    return {pid:records[pid][1] for pid in included}


def run_with_memory(request, folder):
    """Fresh reference/adapter process per run; sample worker and osmium together."""
    configuration=Path(folder)/'request.json'
    result_path=Path(folder)/'result.json'
    configuration.write_text(json.dumps(request))
    pid_path=configuration.with_suffix('.pid')
    with (Path(folder)/'worker-errors.txt').open('w+') as errors:
        process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),
            '--memory-worker',str(configuration),str(result_path)],
            stdout=subprocess.DEVNULL,stderr=errors)
        peak=0; samples=0
        try:
            while True:
                # /proc can expose host PIDs while Popen uses a nested namespace.
                root_pid=int(pid_path.read_text()) if pid_path.exists() else None
                snapshot=process_tree_rss(root_pid) if root_pid is not None else {}
                if snapshot:
                    samples+=1
                    peak=max(peak,sum(snapshot.values()))
                if process.poll() is not None: break
                try: process.wait(timeout=0.05)
                except subprocess.TimeoutExpired: pass
            if process.returncode:
                errors.seek(0)
                raise ValueError(f'memory worker failed (Exit {process.returncode}): {errors.read(1000)}')
        finally:
            if process.poll() is None:
                # Let Python unwind and stop its Rust process group first.
                try: process.send_signal(signal.SIGINT)
                except ProcessLookupError: pass
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    depth=len(next(line for line in Path('/proc/self/status').read_text().splitlines()
                        if line.startswith('NSpid:')).split())-1
                    for pid in (process_tree_rss(root_pid) if root_pid is not None else {}):
                        try:
                            ids=next(line for line in Path(f'/proc/{pid}/status').read_text().splitlines()
                                if line.startswith('NSpid:')).split()[1:]
                            os.kill(int(ids[depth-1]),signal.SIGKILL)
                        except (ProcessLookupError,FileNotFoundError): pass
                    process.kill()
                    process.wait()
    if not samples or not peak: raise ValueError('no process-tree memory samples collected')
    result=json.loads(result_path.read_text())
    result['memory']={'sampled_peak_tree_rss_bytes':peak,'samples':samples}
    return result


def memory_worker(configuration, result_path):
    # Publish atomically before sampling; use the IDs in this procfs view.
    pid_path=Path(configuration).with_suffix('.pid')
    temporary=pid_path.with_suffix('.pid.tmp')
    temporary.write_text(Path('/proc/self/stat').read_text().split(' ',1)[0])
    temporary.replace(pid_path)
    request=json.loads(Path(configuration).read_text())
    unicode_name_contract()  # Same reference configuration, outside backend timing.
    gc.collect()
    result=run_backend(request['backend'],[Path(p) for p in request['paths']],
        Path(request['path']),Path(request['binary']),request['osmium_command'],request['rust_timeout'])
    Path(result_path).write_text(json.dumps(result,allow_nan=False))
    return 0


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input',type=Path,action='append',required=True)
    parser.add_argument('--osmium-command',default='osmium')
    parser.add_argument('--rust-command',type=Path,required=True)
    parser.add_argument('--rust-timeout',type=float,default=1800)
    parser.add_argument('--runs',type=int,default=3)
    parser.add_argument('--measure-memory',action='store_true',
        help='Linux: fresh process per backend, sample summed process-tree RSS every 50 ms')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.measure_memory and (sys.platform!='linux' or not Path('/proc/self/statm').is_file()):
        parser.error('--measure-memory requires Linux /proc')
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
            'comparison':'canonical_json','includes_input_load':True,'measure_memory':args.measure_memory}
        if args.measure_memory:
            report['memory_method']={'metric':'sampled_peak_tree_rss_bytes',
                'sample_interval_seconds':0.05,'fresh_process_per_run':True,
                'scope':'backend Python process plus Rust worker and osmium descendants; excludes benchmark coordinator and JSON validation',
                'limitations':'sampled RSS sum can miss brief peaks and counts shared pages per process; not an exact physical-memory peak'}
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
                    if args.measure_memory:
                        measurement=run_with_memory({'backend':backend,'paths':[str(p) for p in paths],
                            'path':str(path.resolve()),'binary':str(binary),
                            'osmium_command':args.osmium_command,'rust_timeout':args.rust_timeout},folder)
                    else:
                        measurement=run_backend(backend,paths,path,binary,args.osmium_command,args.rust_timeout)
                    features=measurement['features'];counts=measurement['dataset_counts']
                    if not features: raise ValueError('no catalogue waterways; measurement is not useful')
                    output=json.loads(path.read_text())
                    canonical=json.dumps(output,sort_keys=True,ensure_ascii=False,
                        separators=(',',':'),allow_nan=False).encode()
                    digest=hashlib.sha256(canonical).hexdigest()
                    del output,canonical
                    report['runs'].append({'run':run,'backend':backend,**measurement,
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
        if args.measure_memory:
            report['median_sampled_peak_tree_rss_bytes']={b:statistics.median(
                r['memory']['sampled_peak_tree_rss_bytes'] for r in report['runs'] if r['backend']==b)
                for b in ('python','rust')}
        report.update(status='complete',inputs_verified=True)
        save()
        print(f'Bericht: {args.output}; identische Kataloge und Objektzahlen',flush=True)
        return 0
    except (OSError,ValueError,KeyboardInterrupt) as error:
        report.update(status='failed',error=str(error) or 'interrupted');save()
        print(f'Fehler: {error}; Bericht: {args.output}',file=sys.stderr)
        return 1


if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='--memory-worker':
        raise SystemExit(memory_worker(sys.argv[2],sys.argv[3]))
    raise SystemExit(main())

