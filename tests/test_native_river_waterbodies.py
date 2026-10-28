"""Direct standing-water snapshots match the existing Python publisher."""
import hashlib
import json
import os
import shutil

import pytest

from riverfahrplan import connected_waterbodies as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.osm import OsmRelation
from riverfahrplan.pbf import load_pbf_dataset
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data, CASES
from test_native_river_build import worker, osmium, pbf_fixtures, prepare, execute, checked

STATE='.native-waterbodies-state.json'


def checked_water(process,root,exit_code=0):
    assert process.returncode==exit_code,process.stderr
    report=json.loads(process.stdout)
    assert report==json.loads((root/'build-report.json').read_text()) and report['completed']
    assert all(v==0 for v in report['retained_after'].values())
    assert report['waterbodies']['enabled']
    for ack in report['waterbodies']['files']:
        b=(root/ack['path']).read_bytes();assert len(b)==ack['bytes']
        assert hashlib.sha256(b).hexdigest()==ack['sha256']
    assert {p.name for p in root.iterdir() if p.name != '.native-noop-state.json'}=={'rivers','waterbodies','build-report.json','.native-build.json','.native-build.lock'}
    return report


def snapshot(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name!=STATE}


def setup(tmp_path,osmium,case='base',identity='Q1'):
    dataset,ids=data(case)
    if identity!='Q1':
        dataset.ways[10].tags.pop('wikidata',None)
        if identity.startswith('R'):
            dataset.relations[1000]=OsmRelation(1000,{'type':'waterway','waterway':'stream','name':'Bach'},
                [{'type':'way','ref':10,'role':'main_stream'}])
    source=pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/'input.pbf',osmium)
    root=tmp_path/'output';plan=prepare.plan([source],[identity if ids else 'Q999'],root,osmium_command=osmium,waterbodies=True)
    if case=='reservoir':plan['filters'].append('wr/landuse=reservoir')
    return plan,root,source


@pytest.mark.parametrize('case',[c for c in CASES if c!='nonfinite'])
@pytest.mark.parametrize('identity',['Q1','R1000','W10'])
def test_native_snapshot_matches_existing_publication(case,identity,worker,osmium,tmp_path):
    plan,root,source=setup(tmp_path,osmium,case,identity)
    report=checked_water(execute(worker,plan),root,2 if case=='no_success' else 0)
    baseline=tmp_path/'reference';shutil.copytree(root/'rivers',baseline/'rivers')
    dataset=load_pbf_dataset(source,osmium,plan['filters'])
    successful={r['river_id'] for r in report['rivers'] if r['status']=='ok'}
    catalogue=build_catalogue(dataset,successful)
    manifest={'rivers':[{'river_id':id,'artifacts':{'river_json':f'rivers/{id}/river.json',
        'geojson':f'rivers/{id}/river.geojson'}} for id in sorted(successful)]}
    prepared=water.prepare_waterbodies_python(dataset,catalogue,successful)
    findings=[]
    count=water._publish_prepared_waterbodies_reference(prepared,catalogue,manifest,baseline,findings=findings)
    actual=snapshot(root/'waterbodies');index=json.loads(actual.pop('index.json'))
    assert actual==(snapshot(baseline/'waterbodies') if (baseline/'waterbodies').exists() else {})
    assert count==report['waterbodies']['count']==len(index['entries'])
    assert index['successful_river_ids']==sorted(successful)
    assert index['geometry_findings']==report['waterbodies']['geometry_findings']==findings
    assert index['entries']==[e for e in manifest['rivers'] if e.get('entity_kind')=='waterbody']
    assert index['features']==json.loads(json.dumps([r['feature'] for r in prepared['records']]))


@pytest.fixture
def built(worker,osmium,tmp_path):
    plan,root,source=setup(tmp_path,osmium)
    initial=checked_water(execute(worker,plan),root);plan['incremental']=True
    return plan,root,initial


def test_hits_reuse_rivers_and_snapshot(built,worker):
    plan,root,initial=built;before=snapshot(root/'waterbodies')
    result=checked_water(execute(worker,plan),root)
    assert result['cache']['reused']==1 and result['batches']==[]
    assert result['waterbodies']['cache_status']=='reused'
    assert result['waterbodies']['phase_seconds']=={} and result['waterbodies']['plan_estimated_bytes']==0
    assert snapshot(root/'waterbodies')==before


@pytest.mark.parametrize('damage',['missing','bytes','state','extra','symlink'])
def test_damaged_snapshot_rebuilt_without_river_models(built,worker,damage,tmp_path):
    plan,root,initial=built;before=snapshot(root/'waterbodies');path=root/'waterbodies/Q2/Q2.svg'
    if damage=='missing':path.unlink()
    if damage=='bytes':path.write_text('corrupt')
    if damage=='state':(root/'waterbodies'/STATE).write_text('{}')
    if damage=='extra':(root/'waterbodies/extra').write_text('extra')
    if damage=='symlink':
        outside=tmp_path/'outside';outside.write_text('outside');path.unlink();path.symlink_to(outside)
    result=checked_water(execute(worker,plan),root)
    assert result['cache']['reused']==1 and result['batches']==[]
    assert result['waterbodies']['cache_status']=='published' and snapshot(root/'waterbodies')==before
    if damage=='symlink':assert outside.read_text()=='outside'


@pytest.mark.parametrize('installed',[False,True])
def test_snapshot_replacement_journal_recovers(built,worker,installed):
    plan,root,initial=built;before=snapshot(root/'waterbodies');backup=root/'.native-waterbodies-backup'
    if installed:shutil.copytree(root/'waterbodies',backup)
    else:(root/'waterbodies').rename(backup)
    result=checked_water(execute(worker,plan),root)
    assert result['waterbodies']['cache_status']=='reused' and snapshot(root/'waterbodies')==before
    assert not backup.exists()


def test_selection_removes_stale_lakes_from_snapshot(built,worker):
    plan,root,initial=built;plan['river_ids']=['Q999']
    report=checked_water(execute(worker,plan),root,2)
    assert report['waterbodies']['count']==0
    assert set(snapshot(root/'waterbodies'))=={'index.json'}
    assert json.loads((root/'waterbodies/index.json').read_text())['successful_river_ids']==[]
    assert (root/'rivers/Q1/river.json').is_file()


def test_enable_disable_does_not_rebuild_rivers(built,worker):
    plan,root,initial=built;before=snapshot(root/'waterbodies')
    plan['waterbodies']=False;process=execute(worker,plan);assert process.returncode==0
    report=json.loads(process.stdout);assert report['cache']['reused']==1 and report['waterbodies']=={'enabled':False}
    assert snapshot(root/'waterbodies')==before
    plan['waterbodies']=True
    assert checked_water(execute(worker,plan),root)['waterbodies']['cache_status']=='reused'


def test_first_enable_reuses_existing_river_checkpoint(worker,osmium,tmp_path):
    plan,root,source=setup(tmp_path,osmium);plan['waterbodies']=False
    checked(execute(worker,plan),root)
    plan.update(waterbodies=True,incremental=True)
    result=checked_water(execute(worker,plan),root)
    assert result['cache']['reused']==1 and result['batches']==[]
    assert result['waterbodies']['cache_status']=='published'


def test_snapshot_and_input_renaming_keep_content_identity(built,worker,tmp_path):
    plan,root,initial=built;renamed=tmp_path/'renamed';root.rename(renamed)
    source=tmp_path/'renamed.pbf';shutil.copyfile(plan['paths'][0],source)
    plan.update(output_path=str(renamed),paths=[str(source)],workers=1,batch_size=1)
    result=checked_water(execute(worker,plan),renamed)
    assert result['cache']['reused']==1 and result['waterbodies']['cache_status']=='reused'


def test_shared_budget_checks_plan_only_on_snapshot_miss(built,worker,osmium):
    plan,root,initial=built
    with RustWorkerSession(worker) as session:
        session.import_pbf('region',plan['paths'],osmium_command=osmium,filters=plan['filters'],preserve_tag_order=True)
        session.dataset_regional_index('region');stats=session.stats()
    held=sum(stats[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes','retained_regional_index_estimated_bytes','retained_area_index_estimated_bytes'))
    # Only the raw dataset remains held during standing-water publication.
    publication_held=held-stats['retained_regional_index_estimated_bytes']
    plan['retained_limit_bytes']=max(held,publication_held+initial['waterbodies']['plan_estimated_bytes']//2)
    assert plan['retained_limit_bytes'] < publication_held+initial['waterbodies']['plan_estimated_bytes']
    result=checked_water(execute(worker,plan),root)
    assert result['waterbodies']['cache_status']=='reused'
    (root/'waterbodies/Q2/Q2.svg').unlink();before=snapshot(root/'waterbodies')
    state=(root/'waterbodies'/STATE).read_bytes()
    failed=execute(worker,plan)
    assert failed.returncode==1 and 'retained standing-water plan byte estimate limit exceeded' in failed.stderr
    assert snapshot(root/'waterbodies')==before and (root/'waterbodies'/STATE).read_bytes()==state


@pytest.mark.parametrize('kind',['snapshot','backup'])
def test_directory_symlinks_are_rejected_without_write_through(built,worker,tmp_path,kind):
    plan,root,initial=built;outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_text('original')
    target=root/('waterbodies' if kind=='snapshot' else '.native-waterbodies-backup')
    if target.exists():shutil.rmtree(target)
    target.symlink_to(outside,target_is_directory=True)
    process=execute(worker,plan);assert process.returncode==1
    assert snapshot(outside)=={'keep':b'original'}


def test_file_limit_failure_preserves_previous_snapshot(built,worker):
    plan,root,initial=built;before=snapshot(root/'waterbodies');state=(root/'waterbodies'/STATE).read_bytes()
    plan['file_limit_bytes']=1
    process=execute(worker,plan)
    assert process.returncode==1 and snapshot(root/'waterbodies')==before
    assert 'byte limit exceeded' in process.stderr and (root/'waterbodies'/STATE).read_bytes()==state


def test_native_executor_does_not_call_python(worker,osmium,tmp_path):
    plan,root,source=setup(tmp_path,osmium);guards=tmp_path/'guards';guards.mkdir();marker=tmp_path/'called'
    for name in ('python','python3','python3.12'):
        p=guards/name;p.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');p.chmod(0o755)
    checked_water(execute(worker,plan,{**os.environ,'PATH':str(guards),'PYTHONPATH':'/nonexistent'}),root)
    assert not marker.exists()


def test_legacy_plan_and_helper_flag(worker,osmium,tmp_path):
    plan,root,source=setup(tmp_path,osmium);plan.pop('waterbodies')
    report=checked(execute(worker,plan),root);assert report['waterbodies']=={'enabled':False}
    path=tmp_path/'plan.json'
    prepare.main(['--pbf-input',str(source),'--river-id','Q1','--output',str(root),
        '--plan',str(path),'--waterbodies','--osmium-command',osmium])
    assert json.loads(path.read_text())['waterbodies'] is True
