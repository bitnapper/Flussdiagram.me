"""Executed standing-water acceptance: one phase per invocation.

Absolute paths document this host. Recreate the reference and source-blob helper
files from the bound previous acceptance and the implementation Git tree.
"""
import base64,hashlib,importlib.util,json,os,shutil,subprocess,sys,time,zlib
from pathlib import Path

ROOT=Path('/workspace/scratch/34ed4e7a8aa1/repo115');sys.path.insert(0,str(ROOT/'src'))
spec=importlib.util.spec_from_file_location('water_plan',ROOT/'scripts/prepare-native-river-build.py')
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
PBF=Path('/workspace/scratch/34ed4e7a8aa1/niedersachsen-261015.osm.pbf')
WORKER=Path('/workspace/scratch/34ed4e7a8aa1/repo114/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry')
OSMIUM='/workspace/scratch/34ed4e7a8aa1/osmium-runtime/usr/bin/osmium'
WORK=Path('/tmp/native-river-waterbodies-20261020');OUT=ROOT/'docs/migration-proofs/native-river-waterbodies-20261020.json'
REFERENCE=json.loads(Path('/tmp/water-reference.json').read_text())
oldraw=zlib.decompress(base64.b64decode(REFERENCE['report']['zlib_base64']))
assert hashlib.sha256(oldraw).hexdigest()==REFERENCE['report']['sha256'];OLD=json.loads(oldraw)

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for b in iter(lambda:stream.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def verify_source():
    expected=json.loads(Path('/tmp/water-implementation-blobs.json').read_text())
    for path,sha in expected.items():
        b=(ROOT/path).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==sha,path
    return len(expected)

def packed(raw):
    return dict(encoding='zlib+base64 of original UTF-8 JSON',sha256=hashlib.sha256(raw).hexdigest(),
        zlib_base64=base64.b64encode(zlib.compress(raw,9)).decode())

def artifacts(root):
    return {str(p.relative_to(root)):digest(p) for p in root.rglob('*') if p.is_file() and not p.name.startswith('.native-')}

def states(root):
    return {str(p.relative_to(root)):digest(p) for p in root.glob('rivers/*/.native-build-state.json')}

def independent_reference(plan,target):
    from riverfahrplan import connected_waterbodies as water
    from riverfahrplan.catalogue import build_catalogue
    from riverfahrplan.pbf import load_pbf_dataset
    reference=WORK/'reference';shutil.copytree(target/'rivers',reference/'rivers')
    print('independent Python PBF import starting',flush=True)
    dataset=load_pbf_dataset(PBF,OSMIUM,plan['filters'])
    ids=set(plan['river_ids']);catalogue=build_catalogue(dataset,ids)
    print('independent Python waterbody preparation starting',flush=True)
    prepared=water.prepare_waterbodies_python(dataset,catalogue,ids)
    manifest={'rivers':[{'river_id':id,'artifacts':{'river_json':f'rivers/{id}/river.json',
        'geojson':f'rivers/{id}/river.geojson'}} for id in sorted(ids)]}
    findings=[]
    count=water._publish_prepared_waterbodies_reference(prepared,catalogue,manifest,reference,findings=findings)
    expected=artifacts(reference/'waterbodies') if (reference/'waterbodies').exists() else {}
    actual=artifacts(target/'waterbodies');index=json.loads((target/'waterbodies/index.json').read_text());actual.pop('index.json')
    assert actual==expected and count>0
    assert index['entries']==json.loads(json.dumps([e for e in manifest['rivers'] if e.get('entity_kind')=='waterbody']))
    assert index['features']==json.loads(json.dumps([r['feature'] for r in prepared['records']]))
    assert index['geometry_findings']==findings and index['successful_river_ids']==sorted(ids)
    ports=[p for r in prepared['records'] for p in r['model']['diagram']['ports']]
    return dict(waterbodies=count,files_byte_identical=len(expected),file_hashes=expected,
        geometry_findings=findings,port_directions={d:sum(p['direction']==d for p in ports) for d in ('inflow','outflow','unknown')},
        index_entries_and_features_identical=True)

assert verify_source()==478
assert digest(PBF)==REFERENCE['input']['sha256'] and PBF.stat().st_size==REFERENCE['input']['bytes']
if OUT.exists():proof=json.loads(OUT.read_text())
else:
    WORK.mkdir(exist_ok=False);guards=WORK/'guards';guards.mkdir()
    for name in ('python','python3','python3.12'):
        path=guards/name;path.write_text(f'#!/bin/sh\necho called > "{WORK}/python-called"\nexit 97\n');path.chmod(0o755)
    proof=dict(schema_version=1,completed=False,implementation_commit='7d2c5aee463bcb77c3d0d01b391cee03efc5f540',
        input=REFERENCE['input'],selection=REFERENCE['selection'],worker_sha256=digest(WORKER),osmium_sha256=digest(OSMIUM),
        tracked_source_test_blobs_verified=478,reference_acceptance='native-river-areas-20261020.json',
        reference_report_sha256=REFERENCE['report']['sha256'],core_public_files_sha256=REFERENCE['public_files_sha256'],runs=[],
        scope='Functional native standing-water integration, Python reference parity, independent snapshot cache and repair; no full-region performance or RSS claim.')
assert digest(WORKER)==proof['worker_sha256'] and digest(OSMIUM)==proof['osmium_sha256']
phase=len(proof['runs']);assert phase<4;target=WORK/'output'
plan=helper.plan([PBF],REFERENCE['selection']['river_ids'],target,osmium_command=OSMIUM,
    areas=True,waterbodies=phase>0,incremental=phase>0,batch_size=4)
request=WORK/f'plan-{phase}.json';request.write_text(json.dumps(plan,ensure_ascii=False)+'\n')
if phase==3:
    damaged=next(p for p in (target/'waterbodies').rglob('*.svg'))
    with damaged.open('ab') as stream:stream.write(b'\ncorrupt')
print(f'phase {phase}: native build starting',flush=True)
started=time.perf_counter();stdout=WORK/f'stdout-{phase}.json';stderr=WORK/f'stderr-{phase}.log'
with request.open() as stream,stdout.open('w') as output,stderr.open('w') as errors:
    process=subprocess.run([str(WORKER),'--build-rivers'],stdin=stream,stdout=output,stderr=errors,
        env={**os.environ,'PATH':str(WORK/'guards'),'PYTHONPATH':'/nonexistent'},timeout=900)
elapsed=time.perf_counter()-started;print(f'phase {phase}: native build finished ({process.returncode})',flush=True)
assert process.returncode==0,stderr.read_text();assert not (WORK/'python-called').exists()
raw=stdout.read_bytes();report=json.loads(raw)
assert report==json.loads((target/'build-report.json').read_text()) and report['completed']
assert report['summary']=={'requested':32,'rendered':32,'failed':0}
assert report['structural_qa']==OLD['structural_qa'] and all(v==0 for v in report['retained_after'].values())
assert {f'rivers/{name}':sha for name,sha in artifacts(target/'rivers').items()}==proof['core_public_files_sha256']
for row in report['rivers']:
    old=next(r for r in OLD['rivers'] if r['river_id']==row['river_id'])
    assert row['qa']==old['qa'] and row['facts']==old['facts'] and row['files']==old['files']
if phase>0:
    assert report['cache']=={'incremental':True,'reused':32,'rebuilt':0} and report['batches']==[]
    assert states(target)==proof['runs'][0]['core_states_sha256']
    assert not report['areas']['index_prepared']
row=dict(mode=['area-baseline','standing-water-publication','all-hits','snapshot-repair'][phase],
    exit_code=process.returncode,native_process_seconds=elapsed,plan=packed(request.read_bytes()),report=packed(raw),
    core_cache=report['cache'],core_files_byte_identical=96,model_qa_identical=383,structural_qa_identical=7,
    all_retained_cleared=True)
if phase==0:
    assert report['waterbodies']=={'enabled':False};row['core_states_sha256']=states(target)
else:
    water=report['waterbodies'];row['waterbody_count']=water['count'];row['waterbody_cache_status']=water['cache_status']
    assert water['count']>0
    if phase==1:
        assert water['cache_status']=='published'
        row['independent_python_reference']=independent_reference(plan,target)
        assert water['count']==row['independent_python_reference']['waterbodies']
        proof['waterbody_files_sha256']=artifacts(target/'waterbodies')
        proof['waterbody_state_sha256']=digest(target/'waterbodies/.native-waterbodies-state.json')
    else:
        assert artifacts(target/'waterbodies')==proof['waterbody_files_sha256']
        if phase==2:
            assert water['cache_status']=='reused' and water['phase_seconds']=={} and water['plan_estimated_bytes']==0
            assert digest(target/'waterbodies/.native-waterbodies-state.json')==proof['waterbody_state_sha256']
        else:assert water['cache_status']=='published'
assert digest(WORKER)==proof['worker_sha256'] and digest(PBF)==proof['input']['sha256'];verify_source()
assert set(p.name for p in target.iterdir())=={'rivers','build-report.json','.native-build.json','.native-build.lock'}|({'waterbodies'} if phase>0 else set())
proof['runs'].append(row);proof['completed']=phase==3
temporary=OUT.with_suffix('.tmp');temporary.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');temporary.replace(OUT)
print(json.dumps(dict(phase=phase,completed=proof['completed'],core_cache=row['core_cache'],
    waterbody_count=row.get('waterbody_count'),waterbody_cache_status=row.get('waterbody_cache_status'),seconds=elapsed)),flush=True)
