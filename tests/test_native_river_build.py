"""Direct Rust execution connects PBF, bounded models and publication files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from riverfahrplan import pipeline
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.publication_file_rust import _read
from riverfahrplan.structural_qa_rust import decode as decode_structural_qa
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import ROOT, module, worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data

prepare = module('prepare_direct_native_rivers', ROOT/'scripts/prepare-native-river-build.py')


def execute(worker, plan, env=None):
    return subprocess.run([worker,'--build-rivers'],input=json.dumps(plan),
        capture_output=True,text=True,timeout=120,env=env)


def checked(process, output, expected_exit=0):
    assert process.returncode == expected_exit, process.stderr
    report=json.loads(process.stdout)
    assert report == json.loads((output/'build-report.json').read_text())
    assert report['schema_version']==127 and report['completed']
    assert all(value==0 for value in report['retained_after'].values())
    assert set(p.name for p in output.iterdir())=={'rivers','build-report.json','.native-build.json','.native-build.lock'}
    for row in report['rivers']:
        if row['status']=='error':
            assert not (output/'rivers'/row['river_id']).exists()
            continue
        assert len(row['files'])==3
        for file in row['files']:
            content=(output/file['path']).read_bytes()
            assert len(content)==file['bytes']
            assert hashlib.sha256(content).hexdigest()==file['sha256']
    return report


def legacy(session, source, identity, root, osmium, preset='metro',scale='uniform'):
    root.mkdir()
    region=RetainedRegionalIndex(OsmDataset(),session,[source],osmium,
        owns_dataset=True,native_preparation=True)
    try:
        publication=dict(output_path=str(root/'records.jsonl'),metadata_output_path=str(root/'metadata.json'),
            geojson_output_path=str(root/'prepared.geojson'),record_limit_bytes=session._response_limit)
        row=session.dataset_regional_model_batch(region.key,[dict(river_id=identity,save_as='held',publication=publication)],
            way_river_ids={wid: rid for wid, rid in region.way_river_ids.items() if rid == identity},
            include_graph=True,prepare_qa=True,
            prepare_publication=True,prepare_geojson=True,prepare_metadata=True)['jobs'][0]
        assert row['status']=='ok',row
        dataset=_read(Path(publication['output_path']),row['publication'],'held',session._response_limit)
        pipeline.process(identity,dataset,root/'river.json',root/'river.svg',geojson_path=root/'river.geojson',
            model_backend='native',rust_command=session,native_model_key='held',
            compact_native_publication=True,prepared_qa=row['qa'],
            prepared_geojson={'path':Path(publication['geojson_output_path']),'ack':row['geojson']},
            prepared_metadata={'path':Path(publication['metadata_output_path']),'ack':row['metadata']},
            layout_preset=preset,vertical_scale=scale,waterway_link_mode='host')
        return row['qa'],session.dataset_structural_qa(region.key,[identity])
    finally:
        session.drop('held');region.close()


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
@pytest.mark.parametrize('workers',[1,2])
def test_direct_pbf_files_match_existing_publication(name,filename,identity,old,workers,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(reference.load_case(filename,old).to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct'
    plan=prepare.plan([source],[identity],target,osmium_command=osmium,workers=workers)
    report=checked(execute(worker,plan),target)
    with RustWorkerSession(worker) as session:
        qa,structural=legacy(session,source,identity,tmp_path/'legacy',osmium)
    for name in ('river.json','river.geojson','river.svg'):
        assert (target/'rivers'/identity/name).read_bytes()==(tmp_path/'legacy'/name).read_bytes()
    assert report['rivers'][0]['qa']==qa and decode_structural_qa(report['structural_qa'])==structural


@pytest.mark.parametrize('preset',['compact','wide','metro'])
@pytest.mark.parametrize('scale',['uniform','proportional'])
def test_layout_settings_reach_native_publication(preset,scale,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(reference.load_case('simple_river.json').to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium,
        layout_preset=preset,vertical_scale=scale)
    checked(execute(worker,plan),target)
    with RustWorkerSession(worker) as session:legacy(session,source,'QTEST',tmp_path/'legacy',osmium,preset,scale)
    assert (target/'rivers/QTEST/river.svg').read_bytes()==(tmp_path/'legacy/river.svg').read_bytes()


@pytest.mark.parametrize('batch_size',[1,2,3])
def test_failed_identity_does_not_stop_later_jobs(batch_size,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';plan=prepare.plan([source],['QTEST','QABSENT','QOTHER'],target,
        osmium_command=osmium,batch_size=batch_size)
    report=checked(execute(worker,plan),target,2)
    assert report['summary']=={'requested':3,'rendered':2,'failed':1}
    assert [row['river_id'] for row in report['rivers']]==plan['river_ids']
    assert [row['status'] for row in report['rivers']]==['ok','error','ok']
    assert len(report['batches'])==(3+batch_size-1)//batch_size


@pytest.mark.parametrize('failure',['schema','duplicate','traversal','workers','batch','memory','svg_binding','model_binding','missing_pbf'])
def test_invalid_or_fatal_build_leaves_no_output(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    if failure=='schema':plan['schema_version']=0
    if failure=='duplicate':plan['river_ids']*=2
    if failure=='traversal':plan['river_ids']=['Q/../../outside']
    if failure=='workers':plan['workers']=33
    if failure=='batch':plan['batch_size']=0
    if failure=='memory':plan['retained_limit_bytes']=1
    if failure=='svg_binding':plan['svg_request']['output_path']=str(tmp_path/'outside.svg')
    if failure=='model_binding':plan['svg_request']['plan_request']['model']={}
    if failure=='missing_pbf':plan['paths']=[str(tmp_path/'missing.pbf')]
    result=execute(worker,plan)
    assert result.returncode==1 and not result.stdout and result.stderr
    assert not target.exists() and not (tmp_path/'outside.svg').exists()


def test_existing_output_is_never_adopted(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';target.mkdir();(target/'keep').write_bytes(b'original')
    result=execute(worker,prepare.plan([source],['QTEST'],target,osmium_command=osmium))
    assert result.returncode==1
    assert [(p.name,p.read_bytes()) for p in target.iterdir()]==[('keep',b'original')]


@pytest.mark.parametrize('failure',['svg','file_limit'])
def test_publication_failures_remove_partial_files(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';plan=prepare.plan([source],['QTEST','QOTHER'],target,osmium_command=osmium)
    if failure=='svg':plan['svg_request']['component']='unknown'
    else:plan['file_limit_bytes']=1
    report=checked(execute(worker,plan),target,2)
    assert report['summary']=={'requested':2,'rendered':0,'failed':2}
    assert not list((target/'rivers').iterdir())
    if failure=='svg':assert all(row['error']['phase']=='publication' for row in report['rivers'])


def test_executor_never_calls_python(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'direct';guards=tmp_path/'guards';guards.mkdir()
    marker=tmp_path/'python-called'
    for name in ('python','python3','python3.12'):
        script=guards/name;script.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');script.chmod(0o755)
    plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    checked(execute(worker,plan,env={**os.environ,'PATH':str(guards),'PYTHONPATH':'/nonexistent'}),target)
    assert not marker.exists()


def test_multiple_pbf_inputs_share_one_build(worker,osmium,tmp_path):
    elements=data().to_overpass_json()['elements']
    sources=[pbf_fixtures.make_pbf({'elements':[e for e in elements if (e['id']>=100000)==second]},
        tmp_path/f'input-{second}.pbf',osmium) for second in (False,True)]
    combined=pbf_fixtures.make_pbf({'elements':elements},tmp_path/'combined.pbf',osmium)
    target=tmp_path/'direct'
    report=checked(execute(worker,prepare.plan(sources,['QTEST','QOTHER'],target,osmium_command=osmium)),target)
    assert report['summary']=={'requested':2,'rendered':2,'failed':0}
    with RustWorkerSession(worker) as session:
        for identity in ('QTEST','QOTHER'):
            expected=tmp_path/identity
            legacy(session,combined,identity,expected,osmium)
            for name in ('river.json','river.geojson','river.svg'):
                assert (target/'rivers'/identity/name).read_bytes()==(expected/name).read_bytes()


def test_helper_exports_reusable_plan(osmium,tmp_path):
    source=tmp_path/'input.pbf';source.write_bytes(b'fixture')
    output=tmp_path/'direct';file=tmp_path/'plan.json'
    assert prepare.main(['--pbf-input',str(source),'--river-id','QTEST','--output',str(output),
        '--plan',str(file),'--osmium-command',osmium])==0
    plan=json.loads(file.read_text());assert plan['output_path']==str(output) and not output.exists()
    with pytest.raises(FileExistsError):prepare.main(['--pbf-input',str(source),'--river-id','QTEST',
        '--output',str(output),'--plan',str(file)])
