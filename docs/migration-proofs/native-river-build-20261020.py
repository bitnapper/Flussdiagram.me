import hashlib,importlib.util,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path('/workspace/scratch/34ed4e7a8aa1/repo113');sys.path[:0]=[str(ROOT/'src')]
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.publication_file_rust import _read
from riverfahrplan import pipeline
spec=importlib.util.spec_from_file_location('plan',ROOT/'scripts/prepare-native-river-build.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
WORK=Path('/tmp/native-river-build-20261020');WORK.mkdir(exist_ok=False)
PBF=Path('/workspace/scratch/34ed4e7a8aa1/niedersachsen-261015.osm.pbf');WORKER=Path('/workspace/scratch/34ed4e7a8aa1/repo/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry');OSMIUM='/workspace/scratch/34ed4e7a8aa1/osmium-runtime/usr/bin/osmium'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
selected=json.loads((ROOT/'docs/migration-proofs/native-core-selection-20261019.json').read_text());assert digest(PBF)==selected['input']['sha256']
plan=helper.plan([PBF],selected['river_ids'],WORK/'native',osmium_command=OSMIUM)
plan_path=WORK/'plan.json';plan_path.write_text(json.dumps(plan,ensure_ascii=False)+'\n')
guards=WORK/'guards';guards.mkdir();marker=WORK/'python-called'
for name in ('python','python3','python3.12'):
 p=guards/name;p.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');p.chmod(0o755)
started=time.perf_counter()
with plan_path.open() as stream, (WORK/'native-report.json').open('w') as report, (WORK/'native-stderr.log').open('w') as log:
 process=subprocess.run([str(WORKER),'--build-rivers'],stdin=stream,stdout=report,stderr=log,env={**os.environ,'PATH':str(guards),'PYTHONPATH':'/nonexistent'},timeout=900)
assert process.returncode==0,(process.returncode,(WORK/'native-stderr.log').read_text());assert not marker.exists()
native=json.loads((WORK/'native-report.json').read_text());assert native==json.loads((WORK/'native/build-report.json').read_text());assert native['summary']=={'requested':32,'rendered':32,'failed':0};assert all(v==0 for v in native['retained_after'].values())
proof=dict(schema_version=1,completed=False,implementation_commit='6dc43b12215fb7f60f3b7095c910fc0c60e88342',input=selected['input'],selection=selected,worker_sha256=digest(WORKER),osmium_sha256=digest(Path(OSMIUM)),plan_sha256=digest(plan_path),native_report=native,native_report_sha256=digest(WORK/'native-report.json'),python_guard_invoked=False,native_process_seconds=time.perf_counter()-started,scope='Direct river JSON/GeoJSON/SVG and QA, without areas, standing waters, cache or regional site. Reference uses the same native stages with existing Python publication coordination. Execution observations are not a controlled performance comparison.',reference_rows=[],public_files_sha256={})
OUT=ROOT/'docs/migration-proofs/native-river-build-20261020.json'
def save():
 tmp=OUT.with_suffix('.tmp');tmp.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');tmp.replace(OUT)
save();print('native complete and local proof saved',flush=True)
reference=WORK/'reference';reference.mkdir();started=time.perf_counter()
with RustWorkerSession(WORKER,cache_limit_bytes=6144*1024**2) as session:
 region=RetainedRegionalIndex(OsmDataset(),session,[PBF],OSMIUM,owns_dataset=True,native_preparation=True)
 try:
  structural=session.operation({'op':'dataset_structural_qa','key':region.key,'selected_ids':selected['river_ids']})
  assert structural==native['structural_qa']
  for offset in range(0,32,4):
   ids=selected['river_ids'][offset:offset+4];pub=WORK/f'publication-{offset}';pub.mkdir()
   jobs=[dict(river_id=id,save_as=f'job-{i}',publication=dict(output_path=str(pub/f'{i}.jsonl'),geojson_output_path=str(pub/f'{i}.geojson'),metadata_output_path=str(pub/f'{i}.metadata.json'),record_limit_bytes=512*1024**2)) for i,id in enumerate(ids)]
   batch=session.dataset_regional_model_batch(region.key,jobs,way_river_ids=region.way_river_ids,include_graph=True,workers=2,prepare_qa=True,prepare_publication=True,prepare_geojson=True,prepare_metadata=True)
   for job,row in zip(jobs,batch['jobs']):
    assert row['status']=='ok',row
    id=job['river_id'];key=job['save_as'];directory=reference/id;directory.mkdir()
    record=job['publication'];dataset=_read(Path(record['output_path']),row['publication'],key,session._response_limit)
    pipeline.process(id,dataset,directory/'river.json',directory/'river.svg',geojson_path=directory/'river.geojson',model_backend='native',rust_command=session,native_model_key=key,compact_native_publication=True,prepared_qa=row['qa'],prepared_geojson={'path':Path(record['geojson_output_path']),'ack':row['geojson']},prepared_metadata={'path':Path(record['metadata_output_path']),'ack':row['metadata']},layout_preset='metro',vertical_scale='uniform',waterway_link_mode='host',progress=lambda message:None)
    actual=next(r for r in native['rivers'] if r['river_id']==id);assert row['qa']==actual['qa']
    for file in actual['files']:
     name=Path(file['path']).name;content=(directory/name).read_bytes();assert len(content)==file['bytes'];assert hashlib.sha256(content).hexdigest()==file['sha256'];assert (WORK/'native'/file['path']).read_bytes()==content
     proof['public_files_sha256'][file['path']]=file['sha256']
    proof['reference_rows'].append(dict(river_id=id,qa=row['qa'],phase_seconds=row['phase_seconds']))
    session.drop(key)
   save();print('reference checked',offset+len(ids),flush=True)
 finally:region.close()
 stats=session.stats();assert all(v==0 for k,v in stats.items() if k.startswith('retained_') and k!='retained_json_limit');proof['reference_retained_after']=stats
proof.update(completed=True,reference_process_seconds=time.perf_counter()-started,public_files_identical=96,model_qa_identical=True,structural_qa_identical=True,all_original_native_file_hashes_verified=True)
save();print('all 96 files and all QA identical',flush=True)
