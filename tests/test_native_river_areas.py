"""Checkpoint enriched files using the independent Python area geometry reference."""
from copy import deepcopy
import json
import os
import signal
import subprocess
import time

import pytest

from riverfahrplan.areas import AreaIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS, BOUNDARY_FILTER_EXPRESSIONS
from test_native_river_build import worker, osmium, pbf_fixtures, reference, prepare, execute, checked
from test_native_river_build import data as two_rivers
from test_native_river_cache import artifacts, STATE


def dataset(case='relation'):
    result=reference.load_case('simple_river.json');elements=[]
    points=[(9.98,49.99),(10.02,49.99),(10.02,50.03),(9.98,50.03)]
    if case=='boundary':points=[(9.98,49.99),(10,49.99),(10,50.03),(9.98,50.03)]
    if case=='touch':points=[(10,50.02),(10.02,50.02),(10.02,50.03),(10,50.03)]
    for n,(lon,lat) in enumerate(points,1000):elements.append(dict(type='node',id=n,lon=lon,lat=lat))
    tags=dict(boundary='protected_area',name='Schutz 🦖',wikidata='Q20')
    if case in ('admin','level2','level4'):
        tags=dict(boundary='administrative',admin_level={'admin':'8','level2':'2','level4':'4'}[case],name='Gebiet')
    elements.append(dict(type='way',id=5000,nodes=[1000,1001,1002,1003,1000],tags=tags.copy() if case=='way' else {}))
    if case!='way':
        members=[dict(type='way',ref=5000,role='outer')]
        if case=='hole':
            for n,(lon,lat) in enumerate([(9.99,49.995),(10.01,49.995),(10.01,50.025),(9.99,50.025)],1010):
                elements.append(dict(type='node',id=n,lon=lon,lat=lat))
            elements.append(dict(type='way',id=5001,nodes=[1010,1011,1012,1013,1010]))
            members.append(dict(type='way',ref=5001,role='inner'))
        if case=='nested':members.append(dict(type='relation',ref=9999,role='outer'))
        if case=='missing_outer':members[0]['ref']=9999
        if case=='open':elements[-1]['nodes']=[1000,1001,1002]
        elements.append(dict(type='relation',id=6000,tags={'type':'multipolygon',**tags},members=members))
    result.merge_json(dict(elements=elements));return result


def expected_model(plain,sources,osmium):
    boundaries=OsmDataset();source=OsmDataset()
    for path in sources:
        boundaries.merge_dataset(load_pbf_dataset(path,osmium,BOUNDARY_FILTER_EXPRESSIONS))
        source.merge_dataset(load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS))
    index=AreaIndex(boundaries);model=deepcopy(plain)
    model.setdefault('metadata',{})['traversed_areas']=index.intersect(model['main_path'],source.nodes)
    for branch in model['branches']:
        branch['junction_areas']=index.containing_point(branch.get('junction_lon'),branch.get('junction_lat'))
    return model


@pytest.mark.parametrize('case',['way','relation','admin','level2','level4','hole','boundary','touch','nested','missing_outer','open'])
@pytest.mark.parametrize('identity',['QTEST','R900','W100'])
def test_direct_areas_match_python_and_preserve_other_files(case,identity,worker,osmium,tmp_path):
    data=dataset(case)
    if identity!='QTEST':
        for relation in data.relations.values():
            if relation.tags.get('wikidata')=='QTEST':relation.tags.pop('wikidata')
        if identity.startswith('W'):data.relations.pop(900)
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    plain=tmp_path/'plain';target=tmp_path/'enriched'
    plan=prepare.plan([source],[identity],plain,osmium_command=osmium)
    baseline=checked(execute(worker,plan),plain)
    plan.update(output_path=str(target),areas=True)
    report=checked(execute(worker,plan),target)
    a=plain/'rivers'/identity;b=target/'rivers'/identity
    expected=expected_model(json.loads((a/'river.json').read_text()),[source],osmium)
    assert (b/'river.json').read_bytes()==json.dumps(expected,ensure_ascii=False,separators=(',',':')).encode()
    for name in ('river.geojson','river.svg'):assert (b/name).read_bytes()==(a/name).read_bytes()
    row=report['rivers'][0]
    assert row['qa']==baseline['rivers'][0]['qa'] and row['facts']==baseline['rivers'][0]['facts']
    assert row['phase_seconds']['area_enrichment']>=0
    assert report['areas']['enabled'] and report['areas']['index_prepared']
    assert bool(expected['metadata']['traversed_areas'])==(case in ('way','relation','admin'))
    if case=='boundary':
        matches=[v for branch in expected['branches'] for v in branch['junction_areas']]
        assert matches and all(v['match']=='boundary' for v in matches)


def test_area_option_invalidates_both_directions_and_hits_skip_boundary_import(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(dataset().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    checked(execute(worker,plan),target);plain=artifacts(target)
    plan.update(incremental=True,areas=True)
    enriched=checked(execute(worker,plan),target)
    assert enriched['cache']['rebuilt']==1 and enriched['areas']['index_prepared']
    before=artifacts(target);assert before!=plain
    hit=checked(execute(worker,plan),target)
    assert hit['cache']['reused']==1 and hit['batches']==[]
    assert hit['areas']=={'enabled':True,'index_prepared':False,'index':None}
    assert hit['timings']['area_index_seconds']==0 and hit['rivers'][0]['phase_seconds']=={}
    assert artifacts(target)==before
    plan['areas']=False
    rebuilt=checked(execute(worker,plan),target)
    assert rebuilt['cache']['rebuilt']==1 and artifacts(target)==plain
    assert not rebuilt['areas']['index_prepared']


def test_boundary_only_change_invalidates_enriched_checkpoint(worker,osmium,tmp_path):
    target=tmp_path/'output';paths=[]
    for n,case in enumerate(('relation','hole')):
        paths.append(pbf_fixtures.make_pbf(dataset(case).to_overpass_json(),tmp_path/f'input-{n}.pbf',osmium))
    plan=prepare.plan([paths[0]],['QTEST'],target,osmium_command=osmium,areas=True)
    checked(execute(worker,plan),target)
    assert json.loads((target/'rivers/QTEST/river.json').read_text())['metadata']['traversed_areas']
    plan.update(incremental=True,paths=[str(paths[1])])
    report=checked(execute(worker,plan),target)
    assert report['cache']['rebuilt']==1 and report['cache']['reused']==0
    assert json.loads((target/'rivers/QTEST/river.json').read_text())['metadata']['traversed_areas']==[]


@pytest.mark.parametrize('reverse',[False,True])
def test_area_pbf_overlap_follows_input_order(reverse,worker,osmium,tmp_path):
    paths=[]
    for n in range(2):
        data=dataset();data.relations[6000].tags['name']=f'Area {n}'
        paths.append(pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/f'input-{n}.pbf',osmium))
    if reverse:paths.reverse()
    target=tmp_path/'output';plan=prepare.plan(paths,['QTEST'],target,osmium_command=osmium,areas=True)
    checked(execute(worker,plan),target)
    model=json.loads((target/'rivers/QTEST/river.json').read_text())
    assert model==expected_model(model,paths,osmium)
    assert [a['name'] for a in model['metadata']['traversed_areas']]==[f'Area {0 if reverse else 1}']


def test_budget_failure_keeps_prior_files_and_state(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(dataset().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    checked(execute(worker,plan),target);before=artifacts(target);state=(target/'rivers/QTEST'/STATE).read_bytes()
    plan.update(incremental=True,areas=True,retained_limit_bytes=2*1024**2)
    failed=execute(worker,plan)
    assert failed.returncode==1 and 'retained area index byte estimate limit' in failed.stderr
    assert artifacts(target)==before and (target/'rivers/QTEST'/STATE).read_bytes()==state


def test_failed_area_enrichment_preserves_prior_checkpoint(worker,osmium,tmp_path):
    data=dataset()
    data.merge_json({'elements':[dict(type='way',id=7000+n,nodes=[1000,1001,1002,1003,1000],
        tags={'boundary':'protected_area','name':'x'*200+str(n)}) for n in range(100)]})
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium)
    initial=checked(execute(worker,plan),target);before=artifacts(target)
    state=(target/'rivers/QTEST'/STATE).read_bytes()
    plan.update(incremental=True,areas=True,file_limit_bytes=max(f['bytes'] for f in initial['rivers'][0]['files'])+1)
    failed=execute(worker,plan);assert failed.returncode==2,failed.stderr
    row=json.loads(failed.stdout)['rivers'][0]
    assert row['status']=='error' and row['cache_status']=='failed'
    assert row['error']['phase']=='publication' and 'area file output byte limit' in row['error']['message']
    assert artifacts(target)==before and (target/'rivers/QTEST'/STATE).read_bytes()==state


def test_boundary_import_once_across_batches_and_absent_on_hits(worker,osmium,tmp_path):
    data=dataset();data.merge_json(two_rivers().to_overpass_json())
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    calls=tmp_path/'calls';wrapper=tmp_path/'osmium'
    wrapper.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\nexec "{osmium}" "$@"\n');wrapper.chmod(0o755)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST','QOTHER'],target,
        osmium_command=wrapper,areas=True,batch_size=1)
    checked(execute(worker,plan),target)
    assert len(calls.read_text().splitlines())==2
    assert sum('wr/boundary=' in line for line in calls.read_text().splitlines())==1
    calls.write_text('');plan['incremental']=True
    report=checked(execute(worker,plan),target)
    assert report['cache']['reused']==2
    assert len(calls.read_text().splitlines())==1 and 'wr/boundary=' not in calls.read_text()


def test_area_executor_never_calls_python(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(dataset().to_overpass_json(),tmp_path/'input.pbf',osmium)
    guards=tmp_path/'guards';guards.mkdir();marker=tmp_path/'called'
    for name in ('python','python3','python3.12'):
        path=guards/name;path.write_text(f'#!/bin/sh\necho called > "{marker}"\nexit 97\n');path.chmod(0o755)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium,areas=True)
    checked(execute(worker,plan,env={**os.environ,'PATH':str(guards),'PYTHONPATH':'/nonexistent'}),target)
    assert not marker.exists()


def test_legacy_plan_without_area_flag_keeps_plain_contract(worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(dataset().to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST'],target,osmium_command=osmium);plan.pop('areas')
    report=checked(execute(worker,plan),target)
    assert not report['areas']['enabled'] and not report['areas']['index_prepared']
    assert 'traversed_areas' not in json.loads((target/'rivers/QTEST/river.json').read_text())['metadata']


def test_helper_exports_explicit_area_flag(osmium,tmp_path):
    source=tmp_path/'input.pbf';source.write_bytes(b'fixture');out=tmp_path/'plan.json'
    prepare.main(['--pbf-input',str(source),'--river-id','QTEST','--output',str(tmp_path/'output'),
        '--plan',str(out),'--osmium-command',osmium,'--areas'])
    assert json.loads(out.read_text())['areas'] is True


def test_sigkill_checkpoint_already_contains_areas(worker,osmium,tmp_path):
    data=dataset();data.merge_json(two_rivers().to_overpass_json())
    data.nodes[1001].lon=data.nodes[1002].lon=10.2
    source=pbf_fixtures.make_pbf(data.to_overpass_json(),tmp_path/'input.pbf',osmium)
    target=tmp_path/'output';plan=prepare.plan([source],['QTEST']+[f'QABSENT{i}' for i in range(1000)]+['QOTHER'],
        target,osmium_command=osmium,areas=True,batch_size=1)
    request=tmp_path/'plan.json';request.write_text(json.dumps(plan))
    with request.open() as stream,(tmp_path/'stdout').open('w') as stdout,(tmp_path/'stderr').open('w') as stderr:
        process=subprocess.Popen([worker,'--build-rivers'],stdin=stream,stdout=stdout,stderr=stderr)
        try:
            deadline=time.monotonic()+30
            while not (target/'rivers/QTEST'/STATE).exists():
                assert process.poll() is None and time.monotonic()<deadline
                time.sleep(.005)
            process.send_signal(signal.SIGSTOP);process.kill();process.wait(timeout=10)
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=10)
    assert json.loads((target/'rivers/QTEST/river.json').read_text())['metadata']['traversed_areas']
    before=(target/'rivers/QTEST'/STATE).read_bytes()
    plan.update(river_ids=['QTEST','QOTHER'],incremental=True,batch_size=2)
    report=checked(execute(worker,plan),target)
    assert report['cache']=={'incremental':True,'reused':1,'rebuilt':1}
    assert (target/'rivers/QTEST'/STATE).read_bytes()==before
    assert json.loads((target/'rivers/QOTHER/river.json').read_text())['metadata']['traversed_areas']
