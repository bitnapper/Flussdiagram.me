"""Executed acceptance driver: one native area-build phase per invocation.

Absolute paths document this execution host. Recreate reference and source-blob
JSON from native-river-build-20261020.json and the implementation Git tree.
"""
import base64,hashlib,importlib.util,json,os,subprocess,sys,time,zlib
from pathlib import Path

ROOT=Path('/workspace/scratch/34ed4e7a8aa1/repo114');sys.path.insert(0,str(ROOT/'src'))
spec=importlib.util.spec_from_file_location('area_plan',ROOT/'scripts/prepare-native-river-build.py')
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
PBF=Path('/workspace/scratch/34ed4e7a8aa1/niedersachsen-261015.osm.pbf')
WORKER=ROOT/'rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry'
OSMIUM='/workspace/scratch/34ed4e7a8aa1/osmium-runtime/usr/bin/osmium'
WORK=Path('/tmp/native-river-areas-20261020');OUT=ROOT/'docs/migration-proofs/native-river-areas-20261020.json'
REFERENCE=json.loads(Path('/tmp/areas-reference.json').read_text())
oldraw=zlib.decompress(base64.b64decode(REFERENCE['native_report_zlib_base64']))
assert hashlib.sha256(oldraw).hexdigest()==REFERENCE['native_report_sha256'];OLD=json.loads(oldraw)

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def verify_source():
    expected=json.loads(Path('/tmp/areas-implementation-blobs.json').read_text())
    for path,sha in expected.items():
        b=(ROOT/path).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==sha,path
    return len(expected)

def packed(raw):
    return dict(encoding='zlib+base64 of original UTF-8 JSON',sha256=hashlib.sha256(raw).hexdigest(),
        zlib_base64=base64.b64encode(zlib.compress(raw,9)).decode())

def files(target):
    return {str(p.relative_to(target)):digest(p) for p in target.glob('rivers/*/*') if p.name!='.native-build-state.json'}

def states(target):
    return {str(p.relative_to(target)):digest(p) for p in target.glob('rivers/*/.native-build-state.json')}

def independent_reference(target):
    from riverfahrplan.areas import AreaIndex
    from riverfahrplan.osm import OsmDataset
    from riverfahrplan.pbf import load_pbf_dataset,BOUNDARY_FILTER_EXPRESSIONS
    boundaries=load_pbf_dataset(PBF,OSMIUM,BOUNDARY_FILTER_EXPRESSIONS)
    index=AreaIndex(boundaries);del boundaries
    plain={identity:json.loads((WORK/'plain/rivers'/identity/'river.json').read_text()) for identity in REFERENCE['selection']['river_ids']}
    ids={node for model in plain.values() for node in model['main_path']}
    idfile=WORK/'main-node-ids.txt';idfile.write_text(''.join(f'n{node}\n' for node in sorted(ids)))
    nodes=OsmDataset()
    with (WORK/'reference-getid.stderr').open('w') as errors:
        process=subprocess.Popen([OSMIUM,'getid','--no-progress','-i',str(idfile),'-f','osm','-o','-',str(PBF)],stdout=subprocess.PIPE,stderr=errors)
        try:
            nodes.merge_xml(process.stdout);process.stdout.close();assert process.wait(timeout=120)==0
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=10)
    expected_hashes={};main_matches=branch_matches=0
    for identity,model in plain.items():
        matches=index.intersect(model['main_path'],nodes.nodes)
        model['metadata']['traversed_areas']=matches;main_matches+=len(matches)
        for branch in model['branches']:
            found=index.containing_point(branch.get('junction_lon'),branch.get('junction_lat'))
            branch['junction_areas']=found;branch_matches+=len(found)
        expected=json.dumps(model,ensure_ascii=False,separators=(',',':')).encode()
        actual=(target/'rivers'/identity/'river.json').read_bytes();assert actual==expected,identity
        expected_hashes[identity]=hashlib.sha256(expected).hexdigest()
    return dict(river_json_byte_identical_to_python=32,main_area_matches=main_matches,
        branch_area_matches=branch_matches,selected_main_nodes=len(ids),reference_area_count=len(index.areas),
        expected_river_json_sha256=expected_hashes)

count=verify_source();assert count==476
assert PBF.stat().st_size==REFERENCE['input']['bytes'] and digest(PBF)==REFERENCE['input']['sha256']
if OUT.exists():proof=json.loads(OUT.read_text())
else:
    WORK.mkdir(exist_ok=False);guards=WORK/'guards';guards.mkdir()
    for name in ('python','python3','python3.12'):
        path=guards/name;path.write_text(f'#!/bin/sh\necho called > "{WORK}/python-called"\nexit 97\n');path.chmod(0o755)
    proof=dict(schema_version=1,completed=False,implementation_commit='ab3afeb53943b6c8507bd4e99b8f3660a8be933d',
        input=REFERENCE['input'],selection=REFERENCE['selection'],worker_sha256=digest(WORKER),osmium_sha256=digest(OSMIUM),
        tracked_source_test_blobs_verified=count,reference_acceptance='native-river-build-20261020.json',
        reference_report_sha256=REFERENCE['native_report_sha256'],runs=[],
        scope='Functional area integration, Python geometry parity, cache hits and enriched-file repair on 32 pinned rivers; no full-region performance or RSS claim.')
assert digest(WORKER)==proof['worker_sha256'] and digest(OSMIUM)==proof['osmium_sha256']
phase=len(proof['runs']);assert phase<4
print(f'phase {phase}: native build starting',flush=True)
target=WORK/('plain' if phase==0 else 'enriched')
plan=helper.plan([PBF],REFERENCE['selection']['river_ids'],target,osmium_command=OSMIUM,
    batch_size=4,areas=phase>0,incremental=phase>=2)
request=WORK/f'plan-{phase}.json';request.write_text(json.dumps(plan,ensure_ascii=False)+'\n')
if phase==3:
    damaged=target/'rivers'/REFERENCE['selection']['river_ids'][-1]/'river.json'
    with damaged.open('ab') as stream:stream.write(b'\ncorrupt')
started=time.perf_counter();stdout=WORK/f'stdout-{phase}.json';stderr=WORK/f'stderr-{phase}.log'
with request.open() as stream,stdout.open('w') as output,stderr.open('w') as errors:
    process=subprocess.run([str(WORKER),'--build-rivers'],stdin=stream,stdout=output,stderr=errors,
        env={**os.environ,'PATH':str(WORK/'guards'),'PYTHONPATH':'/nonexistent'},timeout=900)
elapsed=time.perf_counter()-started
print(f'phase {phase}: native build finished ({process.returncode})',flush=True)
assert process.returncode==0,stderr.read_text();assert not (WORK/'python-called').exists()
raw=stdout.read_bytes();report=json.loads(raw)
assert report==json.loads((target/'build-report.json').read_text()) and report['completed']
assert report['summary']=={'requested':32,'rendered':32,'failed':0}
assert all(value==0 for value in report['retained_after'].values())
assert report['structural_qa']==OLD['structural_qa']
for row in report['rivers']:
    old=next(r for r in OLD['rivers'] if r['river_id']==row['river_id'])
    assert row['qa']==old['qa'] and row['facts']==old['facts']
actual=files(target);assert len(actual)==96
for path,sha in REFERENCE['public_files_sha256'].items():
    if phase==0 or not path.endswith('/river.json'):assert actual[path]==sha,path
row=dict(mode=['plain-baseline','area-enriched','all-hits','enriched-file-repair'][phase],
    exit_code=process.returncode,native_process_seconds=elapsed,plan=packed(request.read_bytes()),report=packed(raw),
    cache=report['cache'],areas=report['areas'],public_files_sha256=actual,state_files_sha256=states(target),
    model_qa_identical=383,structural_qa_identical=7,all_retained_cleared=True)
if phase==1:
    assert report['cache']['rebuilt']==32 and report['areas']['index_prepared']
    print('independent Python area reference starting',flush=True)
    row['independent_python_reference']=independent_reference(target)
if phase>=2:
    prior=proof['runs'][1];assert actual==prior['public_files_sha256']
    if phase==2:
        assert report['cache']=={'incremental':True,'reused':32,'rebuilt':0}
        assert report['areas']=={'enabled':True,'index_prepared':False,'index':None}
        assert report['batches']==[] and all(r['phase_seconds']=={} for r in report['rivers'])
        assert row['state_files_sha256']==prior['state_files_sha256']
    else:
        assert report['cache']=={'incremental':True,'reused':31,'rebuilt':1}
        assert report['areas']['index_prepared'] and sum(b['jobs'] for b in report['batches'])==1
        repaired=REFERENCE['selection']['river_ids'][-1]
        assert [r['river_id'] for r in report['rivers'] if r['cache_status']=='rendered']==[repaired]
        for path,sha in prior['state_files_sha256'].items():
            if path!=f'rivers/{repaired}/.native-build-state.json':assert row['state_files_sha256'][path]==sha
assert digest(WORKER)==proof['worker_sha256'] and digest(PBF)==proof['input']['sha256'];verify_source()
assert set(p.name for p in target.iterdir())=={'rivers','build-report.json','.native-build.json','.native-build.lock'}
proof['runs'].append(row);proof['completed']=phase==3
temporary=OUT.with_suffix('.tmp');temporary.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');temporary.replace(OUT)
print(json.dumps(dict(phase=phase,completed=proof['completed'],cache=row['cache'],
    seconds=elapsed,reference=row.get('independent_python_reference')),ensure_ascii=False),flush=True)
