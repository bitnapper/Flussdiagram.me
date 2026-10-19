"""Six fresh pinned-PBF builds: schema-113 scan/Python writer versus complete schema-114 object publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
IDS = ['Q1644','Q701512','Q89992007','Q316186','Q3346','Q562356','Q708857','Q161051']
PBF_SHA = '36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input',type=Path,required=True)
    parser.add_argument('--osmium-command',type=Path,required=True)
    parser.add_argument('--rust-command',type=Path,required=True)
    parser.add_argument('--proof',type=Path,default=ROOT/'docs/migration-proofs/niedersachsen-object-publication-20261019.json')
    parser.add_argument('--base-commit',default='302c0f66942e3b7620272d93c087066ab769bab6')
    a=parser.parse_args()
    a.pbf_input=a.pbf_input.resolve();a.osmium_command=a.osmium_command.resolve();a.rust_command=a.rust_command.resolve()
    assert a.pbf_input.stat().st_size==508022013 and hashlib.sha256(a.pbf_input.read_bytes()).hexdigest()==PBF_SHA
    reference=json.loads((ROOT/'docs/migration-proofs/niedersachsen-publication-provenance-20261019.json').read_text())
    worker_sha=hashlib.sha256(a.rust_command.read_bytes()).hexdigest()
    source_paths=['src/riverfahrplan/object_index_rust.py','src/riverfahrplan/object_publication_rust.py','src/riverfahrplan/web_assets.py',
        'src/riverfahrplan/regional.py','rust/catalogue-geometry/src/object_index.rs','rust/catalogue-geometry/src/object_publication.rs',
        'rust/catalogue-geometry/src/main.rs','rust/catalogue-geometry/src/worker_protocol.rs',
        'scripts/check-retained-waterbody-run.py','scripts/check-object-publication.py']
    source_hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in source_paths}
    proof={'schema_version':1,'completed':False,'base_commit':a.base_commit,'river_ids':IDS,
        'input':{'url':'https://download.geofabrik.de/europe/germany/niedersachsen-261015.osm.pbf','bytes':508022013,'sha256':PBF_SHA},
        'worker_sha256':worker_sha,'design':'Three fresh runs per mode, alternating paired order. Same code/binary/PBF/resources. Only object publication changes: schema-113 native key reads plus Python aggregation/writer versus schema-114 fused native scan/aggregation/staged files. Tile inputs stay schema 112 and waterbody publication stays schema 111.',
        'timing_scope':'Instrumented regional.main including native/osmium starts; Python process startup and imports excluded.',
        'wire_scope':'Actual object-index request/response frames, excluding native file I/O. Object phase includes path/cache checks, scan, response validation and shard/cache publication. Python logical model reads count read_text calls and file metadata sizes, not physical I/O.',
        'output_filesystem':'Fresh /tmp trees, following docs/native-tile-cleanup.md; existing staging remnants cause failure.',
        'public_file_exclusions':'Basenames starting with . or build-; .well-known/security.txt included.',
        'public_files_sha256':reference['public_files_sha256'],'runs':[],
        'limitations':['One region/selection/machine; no general speed guarantee.',
            'Nominal 50 ms sum of process-tree RSS; shared pages may count more than once.',
            'No physical I/O or page-cache profiling and no imposed cold cache.',
            'Python still validates the plan and staged output and adopts files; full Rust orchestration is not complete.',
            'Final file adoption is atomic per file, not a transaction across the whole site.']}
    a.proof.parent.mkdir(parents=True,exist_ok=True)
    proof['source_files_sha256']=source_hashes
    baseline_report=None
    baseline_cache=None
    for pair in range(3):
        for mode in (['scanned','published'] if pair%2==0 else ['published','scanned']):
            label=f'{pair+1}-{mode}'
            with tempfile.TemporaryDirectory(prefix='river-object-index-',dir='/tmp') as directory:
                directory=Path(directory);output=directory/'site';measurement=directory/'measurement.json';log=directory/'run.log'
                command=[sys.executable,'scripts/check-retained-waterbody-run.py','--measurement',str(measurement)]
                if mode=='scanned':command.append('--control-object-publication')
                command+=['--pbf-input',str(a.pbf_input),'--output',str(output),'--osmium-command',str(a.osmium_command),
                    '--jobs','1','--layout-preset','metro','--fail-on-render-error','--model-backend','native',
                    '--regional-backend','native','--structural-qa-backend','rust','--native-cache-mib','6144',
                    '--rust-command',str(a.rust_command),'--native-model-batch-size','4','--native-model-workers','2',
                    '--areas-backend','rust','--quiet']
                command+=[arg for identity in IDS for arg in ('--wikidata-id',identity)]
                with log.open('w') as stream:
                    result=subprocess.run(command,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src')},stdout=stream,stderr=subprocess.STDOUT)
                if result.returncode:raise AssertionError(f'{label}: {log.read_text()[-4000:]}')
                row=json.loads(measurement.read_text());row.update(label=label,pair=pair+1)
                assert row['exit_code']==0 and row['all_workers_exited'] and not row['memory']['guard_triggered']
                assert not [p for p in output.rglob('.riverfahrplan-*') if p.exists()]
                hashes={str(p.relative_to(output)):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in output.rglob('*') if p.is_file() and not p.name.startswith(('.','build-'))}
                assert hashes==proof['public_files_sha256'],(label,'public files',len(hashes))
                row.update(public_file_count=len(hashes),public_bytes_equal=True,previous_acceptance_equal=True)
                raw_cache=(output.parent/f'.{output.name}-object-index-cache.json').read_bytes()
                cache=json.loads(raw_cache)
                assert json.dumps(cache,ensure_ascii=True,separators=(',', ':')).encode('ascii')==raw_cache
                row['cache_bytes']=len(raw_cache)
                row['cache_raw_sha256']=hashlib.sha256(raw_cache).hexdigest()
                for entry in cache.values():entry['stamp'][1]=0
                cache_hash=hashlib.sha256(json.dumps(cache,ensure_ascii=True,separators=(',', ':')).encode('ascii')).hexdigest()
                if baseline_cache is None:baseline_cache=cache_hash
                assert cache_hash==baseline_cache,(label,'cache after mtime-only normalization')
                row['cache_equal_normalizing_only_mtime_ns']=True
                row['cache_normalized_sha256']=cache_hash
                report=json.loads((output/'build-report.json').read_text());report.pop('slowest_phase',None)
                if baseline_report is None:baseline_report=report
                assert report==baseline_report,(label,'semantic report')
                row['semantic_report_equal_removing_only_slowest_phase']=True
                metrics=json.loads((output/'build-metrics.json').read_text())
                assert metrics['reused_rivers']==0 and metrics['native_model_batch_request_errors']==0
                row['build_metrics']={k:metrics[k] for k in ['total_run_seconds','publication_records_seconds','publication_records_counts',
                    'native_waterbody_preparation_seconds','connected_waterbodies_seconds','web_catalogue_seconds','web_site_seconds','areas_seconds','parent_peak_rss_mib',
                    'native_model_batch_request_errors','native_model_max_active_workers']}
                for stats in row['source_state_before_manifest']+row['state_before_shutdown']:
                    assert all(v==0 for k,v in stats.items() if k.startswith('retained_') and not k.endswith('_limit')),(label,stats)
                assert len(row['publication_files'])==1 and row['publication_files'][0]['schema_version']==110
                assert row['publication_files'][0]['counts']['node_ids']==0
                frames=row['object_index_rpc_frames']
                assert len(row['object_index_measurements'])==1
                measurement=row['object_index_measurements'][0]
                assert frames and all(f['schema_version']==(114 if mode=='published' else 113) for f in frames)
                if mode=='published':assert len(frames)==1
                assert measurement['python_model_reads']['files']==0
                assert sum(f['files'] for f in frames)==measurement['manifest_model_paths']
                assert len(row['tile_rpc_frames'])==1 and row['tile_rpc_frames'][0]['schema_version']==112
                row['object_rpc_count']=len(frames)
                row['object_request_frame_bytes']=sum(f['request_frame_bytes'] for f in frames)
                row['object_response_frame_bytes']=sum(f['response_frame_bytes'] for f in frames)
                row['object_pipe_bytes']=row['object_request_frame_bytes']+row['object_response_frame_bytes']
                assert len(row['publication_rpc_frames'])==1 and row['publication_rpc_frames'][0]['mode']=='--waterbody-publication'
                proof['runs'].append(row);a.proof.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
                print(label,round(row['cli_seconds'],3),row['object_rpc_count'],row['object_pipe_bytes'],flush=True)
    plans={f['canonical_plan_sha256'] for row in proof['runs'] for f in row['frames']}
    assert len(plans)==1 and next(iter(plans))==reference['canonical_plan_sha256']
    proof['cache_normalized_mtime_only_sha256']=baseline_cache
    proof['cache_normalization']='Only stamp[1] (model mtime_ns) is set to zero; order, keys, relative paths, sizes and all other fields remain unchanged.'
    proof['canonical_plan_sha256']=plans.pop();proof['medians']={}
    for mode in ('scanned','published'):
        rows=[r for r in proof['runs'] if r['label'].endswith('-'+mode)]
        proof['medians'][mode]={'cli_seconds':statistics.median(r['cli_seconds'] for r in rows),
            'peak_process_tree_rss_bytes':statistics.median(r['memory']['peak_rss_bytes'] for r in rows),
            'object_seconds':statistics.median(r['object_index_measurements'][0]['seconds'] for r in rows),
            **{k:statistics.median(r[k] for r in rows) for k in ['object_rpc_count','object_request_frame_bytes','object_response_frame_bytes','object_pipe_bytes']}}
    assert hashlib.sha256(a.rust_command.read_bytes()).hexdigest()==worker_sha
    assert {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in source_paths}==source_hashes
    proof['object_pipe_reduction_percent']=(1-proof['medians']['published']['object_pipe_bytes']/proof['medians']['scanned']['object_pipe_bytes'])*100
    proof['completed']=True;a.proof.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(proof['medians']),flush=True)


if __name__=='__main__':main()
