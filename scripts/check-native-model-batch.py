#!/usr/bin/env python3
"""Compare serial Rust batches with the staged retained-model reference.

Measures model work only on one already imported/indexed region. This does not
measure a website build, peak RAM, cold starts, or a production scaling limit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import time

from flussdiagramme.native_model import _restore
from flussdiagramme.worker_session import RustWorkerSession

STAGES = ('features','connections','transfers','side_networks','branches','finalize')


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()


def model_digest(value):
    # Preserve dictionary/list order: compare the actual neutral model bytes.
    raw = (json.dumps(_restore(value).as_dict(), ensure_ascii=False, indent=2)+'\n').encode()
    return {'bytes':len(raw), 'sha256':hashlib.sha256(raw).hexdigest()}


def run(session, identities, links, mode):
    before = session.stats()
    started = time.perf_counter()
    rows = []
    if mode == 'batch':
        jobs = [{'river_id':identity,'save_as':f'result-{i}'} for i,identity in enumerate(identities)]
        result = session.dataset_regional_model_batch('region', jobs, way_river_ids=links, timeout=1800)
        for item in result['jobs']:
            row = dict(item)
            if row['status'] == 'ok':
                key = row.pop('retained')['key']
                try:row['model'] = model_digest(session.get(key,pointer='/model'))
                finally:session.drop(key)
            rows.append(row)
    else:
        for identity in identities:
            phase = 'selection'
            try:
                session.dataset_regional_subset('region',identity,save_as='single')
                phase = 'start'
                session.dataset_model_start('single',identity,save_as='state')
                for phase in STAGES:
                    options = {'way_river_ids':links} if phase == 'finalize' else {}
                    getattr(session,'dataset_model_'+phase)('single','state',save_as='state',**options)
                rows.append({'river_id':identity,'status':'ok',
                    'model':model_digest(session.get('state',pointer='/model'))})
            except ValueError as error:
                rows.append({'river_id':identity,'status':'error','error':{'phase':phase,
                    'message':str(error).removeprefix('native worker request failed: ')}})
            finally:
                session.drop('state');session.drop('single')
    elapsed = time.perf_counter()-started
    after = session.stats()
    return {'mode':mode,'seconds':elapsed,'jobs':rows,'before':before,'after':after,
            'source_and_counters_preserved':before == after}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input',type=Path,action='append',required=True)
    parser.add_argument('--river-id',action='append',required=True)
    parser.add_argument('--rust-command',type=Path,required=True)
    parser.add_argument('--osmium-command',default='osmium')
    parser.add_argument('--native-cache-mib',type=int,default=2048)
    parser.add_argument('--report',type=Path,required=True)
    args = parser.parse_args()
    if args.report.exists():parser.error('report must not already exist')
    if len(args.river_id)>1024 or args.native_cache_mib<=0:parser.error('invalid batch size/cache budget')
    report = {'schema_version':1,'scope':'neutral models only; warm shared region; no website/RSS/scaling acceptance',
        'python':platform.python_version(),'worker_sha256':digest(args.rust_command),
        'inputs':[{'name':p.name,'bytes':p.stat().st_size,'sha256':digest(p)} for p in args.pbf_input],
        'command':__import__('sys').argv,'runs':[]}
    root = Path(__file__).resolve().parents[1]
    paths = ['rust/catalogue-geometry/src/worker_batch.rs','rust/catalogue-geometry/src/worker_protocol.rs',
             'src/flussdiagramme/worker_session.py','src/flussdiagramme/native_model.py',
             'src/flussdiagramme/native_batch.py','scripts/check-native-model-batch.py']
    report['source_sha256'] = {path:digest(root/path) for path in paths}
    with RustWorkerSession(args.rust_command,cache_limit_bytes=args.native_cache_mib*1024**2) as session:
        started=time.perf_counter()
        session.import_pbf('region',args.pbf_input,osmium_command=args.osmium_command,timeout=1800)
        catalogue,links=session.dataset_catalogue('region',timeout=1800)
        report['catalogue_features']=len(catalogue['features'])
        links={wid:identity for wid,identity in links.items() if identity in set(args.river_id)}
        session.dataset_regional_index('region',timeout=1800)
        report['preparation_seconds']=time.perf_counter()-started
        for mode in ('staged','batch','batch','staged'):
            result=run(session,args.river_id,links,mode)
            report['runs'].append(result)
            print(mode,round(result['seconds'],3),[r['status'] for r in result['jobs']],flush=True)
        def semantic(run):
            return [{k:v for k,v in row.items() if k != 'phase_seconds'} for row in run['jobs']]
        report['models_and_errors_equal']=all(semantic(r)==semantic(report['runs'][0]) for r in report['runs'])
        session.drop('region')
        report['retained_after_close']={k:v for k,v in session.stats().items()
            if k.startswith('retained_') and k!='retained_json_limit'}
    report['passed'] = (report['models_and_errors_equal']
        and all(r['source_and_counters_preserved'] for r in report['runs'])
        and not any(report['retained_after_close'].values()))
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return int(not report['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
