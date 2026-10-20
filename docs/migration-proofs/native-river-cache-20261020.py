"""One accepted real-PBF cache phase per invocation; checkpoint JSON after every phase."""
import base64,hashlib,importlib.util,json,os,signal,subprocess,sys,time,zlib
from pathlib import Path
ROOT=Path('/workspace/scratch/34ed4e7a8aa1/repo113');sys.path.insert(0,str(ROOT/'src'))
spec=importlib.util.spec_from_file_location('plan',ROOT/'scripts/prepare-native-river-build.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
PBF=Path('/workspace/scratch/34ed4e7a8aa1/niedersachsen-261015.osm.pbf')
WORKER=Path('/workspace/scratch/34ed4e7a8aa1/repo/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry')
OSMIUM='/workspace/scratch/34ed4e7a8aa1/osmium-runtime/usr/bin/osmium'
WORK=Path('/tmp/native-river-cache-20261020');OUT=ROOT/'docs/migration-proofs/native-river-cache-20261020.json'
REFERENCE=json.loads(Path('/tmp/resume-reference.json').read_text())
oldraw=zlib.decompress(base64.b64decode(REFERENCE['native_report_zlib_base64']));assert hashlib.sha256(oldraw).hexdigest()==REFERENCE['native_report_sha256'];OLD=json.loads(oldraw)
def digest(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def verify_source():
 expected=json.loads(Path('/tmp/resume-implementation-blobs.json').read_text())
 for p,sha in expected.items():
  b=(ROOT/p).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==sha,p
 return len(expected)
def packed(raw):return dict(encoding='zlib+base64 of original UTF-8 JSON',sha256=hashlib.sha256(raw).hexdigest(),zlib_base64=base64.b64encode(zlib.compress(raw,9)).decode())
def state_hashes(target):return {str(p.relative_to(target)):digest(p) for p in target.glob('rivers/*/.native-build-state.json')}
def files(target):return {str(p.relative_to(target)):digest(p) for p in target.glob('rivers/*/*') if p.name!='.native-build-state.json'}
def save(proof):
 tmp=OUT.with_suffix('.tmp');tmp.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');tmp.replace(OUT)
count=verify_source();assert count==475
assert digest(PBF)==REFERENCE['input']['sha256'] and PBF.stat().st_size==REFERENCE['input']['bytes']
if OUT.exists():proof=json.loads(OUT.read_text())
else:
 WORK.mkdir(exist_ok=False);guards=WORK/'guards';guards.mkdir()
 for name in ('python','python3','python3.12'):
  p=guards/name;p.write_text(f'#!/bin/sh\necho called > "{WORK}/python-called"\nexit 97\n');p.chmod(0o755)
 proof=dict(schema_version=1,completed=False,implementation_commit='bbd768bfea79a63746c2ac09eb4a18222c5f1a53',input=REFERENCE['input'],selection=REFERENCE['selection'],worker_sha256=digest(WORKER),osmium_sha256=digest(OSMIUM),tracked_source_test_blobs_verified=count,reference_acceptance='native-river-build-20261020.json',reference_report_sha256=REFERENCE['native_report_sha256'],public_files_sha256=REFERENCE['public_files_sha256'],runs=[],scope='Functional acceptance of native process interruption, resume, all hits and one-file repair on 32 pinned rivers. No controlled full-regional performance or RSS claim; input and native index/structural QA are still recomputed.')
assert digest(WORKER)==proof['worker_sha256'] and digest(OSMIUM)==proof['osmium_sha256']
phase=len(proof['runs']);assert phase<4
plan=helper.plan([PBF],REFERENCE['selection']['river_ids'],WORK/'output',osmium_command=OSMIUM,batch_size=1 if phase==0 else 4,incremental=phase>0)
request=WORK/f'plan-{phase}.json';request.write_text(json.dumps(plan,ensure_ascii=False)+'\n')
if phase==3:
 repair=REFERENCE['selection']['river_ids'][-1];path=WORK/'output/rivers'/repair/'river.svg'
 with path.open('ab') as f:f.write(b'\ncorrupt')
 assert digest(path)!=proof['public_files_sha256'][f'rivers/{repair}/river.svg']
started=time.perf_counter();environment={**os.environ,'PATH':str(WORK/'guards'),'PYTHONPATH':'/nonexistent'}
stdout=WORK/f'stdout-{phase}.json';stderr=WORK/f'stderr-{phase}.log'
with request.open() as stream,stdout.open('w') as output,stderr.open('w') as errors:
 if phase==0:
  process=subprocess.Popen([str(WORKER),'--build-rivers'],stdin=stream,stdout=output,stderr=errors,env=environment)
  try:
   first=plan['river_ids'][0];deadline=time.monotonic()+300
   while not (WORK/'output/rivers'/first/'.native-build-state.json').exists():
    assert process.poll() is None,stderr.read_text()
    assert time.monotonic()<deadline,'first real checkpoint timeout'
    time.sleep(.005)
   process.send_signal(signal.SIGSTOP);process.kill();process.wait(timeout=20)
  finally:
   if process.poll() is None:process.kill();process.wait(timeout=20)
 else:process=subprocess.run([str(WORKER),'--build-rivers'],stdin=stream,stdout=output,stderr=errors,env=environment,timeout=900)
elapsed=time.perf_counter()-started
assert not (WORK/'python-called').exists()
row=dict(mode=['interrupted-fresh','resumed','all-hits','one-file-repair'][phase],exit_code=process.returncode,process_seconds=elapsed,plan=packed(request.read_bytes()),stderr_sha256=digest(stderr))
target=WORK/'output'
if phase==0:
 assert process.returncode==-signal.SIGKILL
 states=state_hashes(target);assert 1<=len(states)<32
 row['published_checkpoints_sha256']=states
 for rel in states:
  state=json.loads((target/rel).read_text());id=state['river_id']
  for f in state['row']['files']:assert digest(target/f['path'])==REFERENCE['public_files_sha256'][f['path']]
else:
 assert process.returncode==0,stderr.read_text()
 raw=stdout.read_bytes();report=json.loads(raw);assert report==json.loads((target/'build-report.json').read_text());assert report['completed']
 assert report['summary']=={'requested':32,'rendered':32,'failed':0}
 assert all(v==0 for v in report['retained_after'].values())
 assert report['structural_qa']==OLD['structural_qa']
 for r in report['rivers']:
  prior=next(x for x in OLD['rivers'] if x['river_id']==r['river_id']);assert r['qa']==prior['qa'] and r['facts']==prior['facts'] and r['files']==prior['files']
 assert files(target)==proof['public_files_sha256']
 assert set(p.name for p in target.iterdir())=={'rivers','build-report.json','.native-build.json','.native-build.lock'}
 states=state_hashes(target);assert len(states)==32
 if phase==1:
  assert report['cache']['reused']==len(proof['runs'][0]['published_checkpoints_sha256'])
  assert report['cache']['rebuilt']==32-report['cache']['reused']
  for name,sha in proof['runs'][0]['published_checkpoints_sha256'].items():assert states[name]==sha
 if phase==2:
  assert report['cache']=={'incremental':True,'reused':32,'rebuilt':0}
  assert report['batches']==[] and all(r['phase_seconds']=={} for r in report['rivers'])
  assert states==proof['runs'][1]['state_files_sha256']
 if phase==3:
  assert report['cache']=={'incremental':True,'reused':31,'rebuilt':1}
  assert sum(b['jobs'] for b in report['batches'])==1
  assert [r['river_id'] for r in report['rivers'] if r['cache_status']=='rendered']==[repair]
  for name,sha in proof['runs'][2]['state_files_sha256'].items():
   if name!=f'rivers/{repair}/.native-build-state.json':assert states[name]==sha
 row.update(report=packed(raw),cache=report['cache'],state_files_sha256=states,public_files_identical=96,model_qa_identical=383,structural_qa_identical=7,all_retained_cleared=True)
assert digest(WORKER)==proof['worker_sha256'] and digest(PBF)==proof['input']['sha256'];verify_source()
proof['runs'].append(row);proof['completed']=phase==3;save(proof)
print(json.dumps(dict(phase=phase,mode=row['mode'],completed=proof['completed'],seconds=elapsed,cache=row.get('cache'),checkpoints=len(row.get('published_checkpoints_sha256',{}))),indent=2),flush=True)
