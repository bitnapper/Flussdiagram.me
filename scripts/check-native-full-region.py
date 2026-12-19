#!/usr/bin/env python3
"""Pinned Niedersachsen whole-extract acceptance against the installed #517 runtime.

Use the frozen implementation checkout and its source manifest, not a modified
working tree. This is a functional/cache check, not a timing comparison.
"""
from pathlib import Path
import argparse,hashlib,json,subprocess,sys,os,time,base64,zlib
parser=argparse.ArgumentParser(description='Complete fixed-extract installed native CLI acceptance, cache and repair')
for key in ('source-root','workdir','installed-runtime','osmium','pbf','source-manifest','implementation-commit','main-commit','reference-catalogue'):
 parser.add_argument('--'+key,required=True)
args=parser.parse_args()
ROOT=Path(args.source_root).resolve(); WORK=Path(args.workdir).resolve();WORK.mkdir()
OLD=Path(args.installed_runtime).resolve();worker=OLD/'installed/bin/flussdiagramme-catalogue-geometry';package=OLD/'python-package';osmium=Path(args.osmium).resolve();pbf=Path(args.pbf).resolve();out=WORK/'dist-niedersachsen'
def sha(b):return hashlib.sha256(b).hexdigest()
def pack(b):return dict(encoding='zlib+base64',sha256=sha(b),zlib_base64=base64.b64encode(zlib.compress(b,9)).decode())
manifest=json.loads(Path(args.source_manifest).read_bytes());prev=json.loads((ROOT/'docs/migration-proofs/native-runtime-profile-20261021.json').read_bytes());reference=Path(args.reference_catalogue);assert sha(reference.read_bytes())==prev['public_files_sha256']['catalogue.geojson'];cat=json.loads(reference.read_bytes());features=[f for f in cat['features'] if f['properties'].get('entity_kind')!='waterbody'];ids=sorted(f['properties'].get('river_id') or f['properties']['wikidata_id'] for f in features);assert len(ids)==12085
config=WORK/'runtime.json';config.write_text(json.dumps(prev['runtime_config']));guards=WORK/'guards';guards.mkdir();marker=WORK/'unexpected-python'
for name in ['python','python3','python3.12']:
 p=guards/name;p.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');p.chmod(0o755)
for p in (ROOT/'src/flussdiagramme').rglob('*.py'):assert p.read_bytes()==(package/p.relative_to(ROOT/'src')).read_bytes()
worker_sha=sha(worker.read_bytes());osmium_sha=sha(osmium.read_bytes())
def verify():
 for p,s in manifest.items():
  b=(ROOT/p).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==s,p
 assert sha(pbf.read_bytes())==prev['input']['sha256'];assert sha(worker.read_bytes())==worker_sha and sha(osmium.read_bytes())==osmium_sha
cmd=[sys.executable,'-m','flussdiagramme.regional_cli','--build-engine','rust','--rust-command',str(worker),'--runtime-config',str(config),'--pbf-input',str(pbf),'--osmium-command',str(osmium),'--output',str(out),'--jobs','2','--native-cache-mib','6144','--layout-preset','metro']
env={**os.environ,'PATH':str(guards),'PYTHONPATH':str(package)}
proof=dict(driver_sha256=sha(Path(__file__).read_bytes()),schema_version=1,completed=False,implementation_commit=args.implementation_commit,main_commit=args.main_commit,input=prev['input'],worker_sha256=worker_sha,osmium_sha256=osmium_sha,source_test_blobs=manifest,tracked_source_test_blobs_verified=len(manifest),requested_count=len(ids),selection='Complete source catalogue, no IDs and no bounding box; Niedersachsen extract only.',runs=[],scope='Full-extract functional acceptance, cache and repair. No controlled Python/Rust speed or RSS claim.')
def save(): (WORK/'proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
def public_hashes():return {p.relative_to(out/'site').as_posix():sha(p.read_bytes()) for p in (out/'site').rglob('*') if p.is_file() and not p.name.startswith('.')}
def snapshot(m):return sha(json.dumps(m,sort_keys=True,separators=(',',':')).encode())
old_report=json.loads(zlib.decompress(base64.b64decode(prev['runs'][0]['report']['zlib_base64'])));anchor_qa={r['river_id']:r['qa'] for r in old_report['rivers']}; anchors={k:v for k,v in prev['public_files_sha256'].items() if k.startswith('rivers/') and not k.endswith('.html')};base_files=None;first=None
for mode in ['fresh','all_hits','repair_index']:
 verify()
 if mode=='repair_index':(out/'site/web-index.json').write_text('damaged')
 command=cmd+(['--incremental'] if mode!='fresh' else [])
 print('starting',mode,flush=True);started=time.perf_counter();last=-1
 with (WORK/f'{mode}-stdout.log').open('w') as stdout,(WORK/f'{mode}-stderr.log').open('w') as stderr:
  child=subprocess.Popen(command,env=env,cwd=OLD/'installed',stdout=stdout,stderr=stderr)
  while child.poll() is None:
   try:
    partial=json.loads((out/'build-report.json').read_bytes());processed=partial.get('processed',partial.get('summary',{}).get('requested',0) if partial.get('completed') else 0)
    if processed//100!=last:
     last=processed//100;proof['progress']=dict(mode=mode,processed=processed,seconds=time.perf_counter()-started,summary=partial.get('summary'));save();print(mode,'processed',processed,'/',len(ids),flush=True)
   except (OSError,ValueError):pass
   time.sleep(5)
 seconds=time.perf_counter()-started
 assert child.returncode==0,(child.returncode,(WORK/f'{mode}-stderr.log').read_text()[-2000:]);b=(out/'build-report.json').read_bytes();(WORK/f'{mode}-report.json').write_bytes(b);r=json.loads(b);assert r['completed'];assert [row['river_id'] for row in r['rivers']]==ids;assert all(n==0 for n in r['retained_after'].values()) and not marker.exists()
 errors=[row for row in r['rivers'] if row['status']=='error'];assert not errors, errors
 review=[row for row in r['rivers'] if row['status'] in ['deferred','review_required']];assert len(review)==1 and review[0]['river_id']=='Q258109' and review[0]['status']=='deferred'
 actual=public_hashes();assert all(actual.get(k)==v for k,v in anchors.items());assert {row['river_id']:row['qa'] for row in r['rivers'] if row['river_id'] in anchor_qa}==anchor_qa
 if mode=='fresh':base_files=actual;first=r;(WORK/'public-files-sha256.json').write_text(json.dumps(actual,sort_keys=True));proof['fresh_report']=pack(b)
 else:
  assert actual==base_files;assert r['cache']['reused']==first['summary']['rendered'];assert r['structural_qa']==first['structural_qa'];assert r['publication']['cache_status']==('reused' if mode=='all_hits' else 'published')
 catalogue=json.loads((out/'site/catalogue.geojson').read_bytes());flow=[f for f in catalogue['features'] if f['properties'].get('entity_kind')!='waterbody'];assert sorted(f['properties'].get('river_id') or f['properties']['wikidata_id'] for f in flow)==ids;ok={row['river_id'] for row in r['rivers'] if row['status']=='ok'};assert all(f['properties']['diagram_available']==((f['properties'].get('river_id') or f['properties']['wikidata_id']) in ok) for f in flow)
 verify();proof['runs'].append(dict(mode=mode,exit_code=0,cli_seconds=seconds,report_sha256=sha(b),summary=r['summary'],cache=r['cache'],workers=r['workers'],batches=len(r['batches']),errors=errors,review=review,retained_after=r['retained_after'],publication={k:v for k,v in r['publication'].items() if k not in ['files','website']},public_file_count=len(actual),public_snapshot_sha256=snapshot(actual),anchors_byte_equal=len(anchors),anchor_qa_equal=len(anchor_qa)));proof['completed']=mode=='repair_index';proof.pop('progress',None);save();print('accepted',mode,r['summary'],len(actual),'files',round(seconds,3),'seconds',flush=True)
