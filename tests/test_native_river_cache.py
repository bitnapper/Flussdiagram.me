"""Native checkpoints validate contents and survive interrupted directory replacement."""
import json
from copy import deepcopy
import os
import shutil
import signal
import subprocess
import time

import pytest

from test_native_river_build import worker, osmium, pbf_fixtures, data, prepare, execute, checked

STATE='.native-build-state.json'


@pytest.fixture
def build(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output'
    plan=prepare.plan([source],['QTEST','QOTHER'],target,osmium_command=osmium,batch_size=1)
    initial=checked(execute(worker,plan),target)
    plan['incremental']=True
    return plan,target,initial


def artifacts(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.glob('rivers/*/*') if p.name!=STATE}


def test_all_hits_skip_model_batches_and_keep_qa_and_files(build,worker):
    plan,target,initial=build;before=artifacts(target)
    result=checked(execute(worker,plan),target)
    assert result['cache']=={'incremental':True,'reused':2,'rebuilt':0}
    assert result['batches']==[] and artifacts(target)==before
    for actual,old in zip(result['rivers'],initial['rivers']):
        assert actual['cache_status']=='reused' and actual['phase_seconds']=={}
        assert actual['qa']==old['qa'] and actual['facts']==old['facts'] and actual['files']==old['files']
    assert result['structural_qa']==initial['structural_qa']


@pytest.mark.parametrize('damage',['missing','bytes','invalid_state','foreign_identity','row','no_report'])
def test_damaged_artifacts_or_state_are_rebuilt(build,worker,damage):
    plan,target,initial=build;case=target/'rivers/QTEST';before=artifacts(target)
    if damage=='missing':(case/'river.svg').unlink()
    if damage=='bytes':(case/'river.json').write_bytes(b'corrupt')
    if damage=='invalid_state':(case/STATE).write_text('{}')
    if damage in ('foreign_identity','row'):
        value=json.loads((case/STATE).read_text())
        if damage=='foreign_identity':value['river_id']='QOTHER'
        else:value['row']['qa']['findings']=[];value['row']['facts']['name']='changed'
        (case/STATE).write_text(json.dumps(value))
    if damage=='no_report':(target/'build-report.json').unlink()
    result=checked(execute(worker,plan),target)
    assert result['cache']['reused']==(2 if damage=='no_report' else 1)
    assert result['cache']['rebuilt']==(0 if damage=='no_report' else 1)
    assert artifacts(target)==before


@pytest.mark.parametrize('change',['layout','scale','css','rules','normalization','pbf'])
def test_content_and_render_rules_invalidate_cache(build,worker,change,tmp_path,osmium):
    plan,target,initial=build
    if change=='layout':plan['svg_request']['plan_request']['layout']['width']+=1
    if change=='scale':plan['svg_request']['plan_request']['vertical_scale']='proportional'
    if change=='css':plan['svg_request']['stylesheet']+='\n/* changed */'
    if change=='rules':plan['model_configuration']['branches']['minimum_km']+=0.01
    if change=='normalization':plan['casefold']['Z']='z-changed'
    if change=='pbf':
        dataset=data();dataset.nodes[1].tags['note']='changed'
        source=pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/'changed.pbf',osmium)
        plan['paths']=[str(source)]
    result=execute(worker,plan)
    assert result.returncode==0,result.stderr
    report=json.loads(result.stdout)
    assert report['cache']['reused']==0 and report['cache']['rebuilt']==2


def test_input_renaming_and_scheduling_do_not_invalidate(build,worker,tmp_path):
    plan,target,initial=build
    source=tmp_path/'renamed.pbf';shutil.copyfile(plan['paths'][0],source);plan['paths']=[str(source)]
    plan['batch_size']=2;plan['workers']=1;plan['retained_limit_bytes']*=2
    result=checked(execute(worker,plan),target)
    assert result['cache']['reused']==2 and result['batches']==[]


@pytest.mark.parametrize('kind',['root','rivers','case'])
def test_symlinks_are_not_adopted_or_written_through(build,worker,tmp_path,kind):
    plan,target,initial=build
    outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_text('original')
    if kind=='root':
        alias=tmp_path/'alias';alias.symlink_to(target,target_is_directory=True);plan['output_path']=str(alias)
    elif kind=='rivers':
        shutil.rmtree(target/'rivers');(target/'rivers').symlink_to(outside,target_is_directory=True)
    else:
        shutil.rmtree(target/'rivers/QTEST');(target/'rivers/QTEST').symlink_to(outside,target_is_directory=True)
    process=execute(worker,plan)
    assert process.returncode==(2 if kind=='case' else 1)
    assert (outside/'keep').read_text()=='original' and len(list(outside.iterdir()))==1


def test_unowned_existing_output_is_rejected(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';target.mkdir();(target/'keep').write_text('original')
    plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium,incremental=True)
    assert execute(worker,plan).returncode==1
    assert [(p.name,p.read_text()) for p in target.iterdir()]==[('keep','original')]


@pytest.mark.parametrize('installed',[False,True])
def test_interrupted_replacement_is_recovered(build,worker,installed):
    plan,target,initial=build;before=artifacts(target)
    backups=target/'.native-build-backups';backups.mkdir()
    if installed:shutil.copytree(target/'rivers/QTEST',backups/'QTEST')
    else:(target/'rivers/QTEST').rename(backups/'QTEST')
    stale=target/'.riverfahrplan-build-interrupted';stale.mkdir();(stale/'partial').write_text('partial')
    (target/'.native-build-report-interrupted').write_text('{partial')
    result=checked(execute(worker,plan),target)
    assert result['cache']['reused']==2 and artifacts(target)==before
    assert not backups.exists() and not stale.exists()


@pytest.mark.parametrize('failure',['svg','file_limit'])
def test_failed_rebuild_preserves_old_files_but_never_reports_a_hit(build,worker,failure):
    plan,target,initial=build;before=artifacts(target)
    if failure=='svg':plan['svg_request']['component']='invalid'
    else:plan['file_limit_bytes']=1
    result=execute(worker,plan);assert result.returncode==2,result.stderr
    report=json.loads(result.stdout)
    assert report['cache']=={'incremental':True,'reused':0,'rebuilt':0}
    assert all(row['status']=='error' and row['cache_status']=='failed' for row in report['rivers'])
    assert artifacts(target)==before
    result=execute(worker,plan);assert json.loads(result.stdout)['cache']['reused']==0
    plan['svg_request']['component']='document'
    plan['file_limit_bytes']=512*1024**2
    assert checked(execute(worker,plan),target)['cache']['reused']==2


def test_fatal_incremental_failure_preserves_completed_output(build,worker):
    plan,target,initial=build;before=artifacts(target)
    plan['retained_limit_bytes']=1
    assert execute(worker,plan).returncode==1
    assert artifacts(target)==before
    plan['retained_limit_bytes']=6144*1024**2
    assert checked(execute(worker,plan),target)['cache']['reused']==2


def test_output_lock_is_exclusive_and_released(build,worker):
    fcntl=pytest.importorskip('fcntl');plan,target,initial=build;before=artifacts(target)
    with (target/'.native-build.lock').open('r+') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        process=execute(worker,plan)
        assert process.returncode==1 and 'locked' in process.stderr
        assert artifacts(target)==before
    assert checked(execute(worker,plan),target)['cache']['reused']==2


def test_killed_process_resumes_published_checkpoints(worker,osmium,tmp_path):
    if not hasattr(signal,'SIGSTOP'):pytest.skip('POSIX stop signal required')
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output'
    plan=prepare.plan([source],['QTEST']+[f'QABSENT{i}' for i in range(1000)]+['QOTHER'],target,
        osmium_command=osmium,batch_size=1)
    request=tmp_path/'request.json';request.write_text(json.dumps(plan))
    with request.open() as stream:
        process=subprocess.Popen([worker,'--build-rivers'],stdin=stream,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+30
            while not (target/'rivers/QTEST'/STATE).exists():
                assert process.poll() is None,'process exited before checkpoint'
                assert time.monotonic()<deadline,'checkpoint timeout'
                time.sleep(0.002)
            process.send_signal(signal.SIGSTOP);process.kill();process.communicate(timeout=10)
        finally:
            if process.poll() is None:process.kill();process.communicate(timeout=10)
    before={p.name:p.read_bytes() for p in (target/'rivers/QTEST').iterdir()}
    plan.update(incremental=True,river_ids=['QTEST','QOTHER'])
    result=checked(execute(worker,plan),target)
    assert result['cache']=={'incremental':True,'reused':1,'rebuilt':1}
    assert {p.name:p.read_bytes() for p in (target/'rivers/QTEST').iterdir()}==before


def test_changed_selection_preserves_unrequested_checkpoints(build,worker):
    plan,target,initial=build;before=artifacts(target)
    plan['river_ids']=['QOTHER'];result=checked(execute(worker,plan),target)
    assert [r['river_id'] for r in result['rivers']]==['QOTHER'] and result['cache']['reused']==1
    assert artifacts(target)==before


def test_original_schema_127_plan_without_incremental_flag_still_builds(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(data().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    del plan['incremental']
    assert checked(execute(worker,plan),target)['cache']['incremental'] is False


def test_incremental_execution_does_not_require_python(build,worker,tmp_path):
    plan,target,initial=build;guards=tmp_path/'guards';guards.mkdir();marker=tmp_path/'python-called'
    for name in ('python','python3','python3.12'):
        script=guards/name;script.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');script.chmod(0o755)
    report=checked(execute(worker,plan,env={**os.environ,'PATH':str(guards),'PYTHONPATH':'/nonexistent'}),target)
    assert report['cache']['reused']==2 and not marker.exists()


def test_plan_edits_do_not_mutate_shared_rules_or_other_plans(tmp_path):
    from riverfahrplan.catalogue_rust import unicode_name_contract
    source=tmp_path/'input.pbf';source.write_bytes(b'fixture')
    before=deepcopy(unicode_name_contract())
    first=prepare.plan([source],['QTEST'],tmp_path/'first')
    second=prepare.plan([source],['QTEST'],tmp_path/'second')
    pristine=deepcopy(second)
    first['casefold']['Z']='changed'
    first['model_configuration']['finalize']['casefold']['A']='changed'
    first['model_configuration']['features']['feature_specs'].clear()
    assert unicode_name_contract()==before
    assert second==pristine
