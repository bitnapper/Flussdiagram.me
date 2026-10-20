"""Keep fresh/cache/diagnostic profiles separate and preserve actual RPC counts."""
import base64
import cProfile
import importlib.util
import json
import gzip
from pathlib import Path
import subprocess
import zlib
import pytest
ROOT=Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location('core_profile',ROOT/'scripts/profile-native-core.py')
profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)


def catalogue():
    ids=[*profile.ANCHORS,*['Q'+str(i+100) for i in range(12)],*['R'+str(i+1) for i in range(12)],*['W'+str(i+1) for i in range(12)]]
    return {'features':[{'properties':{'river_id':identity,'wikidata_id':None,'name':identity,
        'waterway_types':[['river'],['canal'],['stream'],['ditch']][i%4],'geometry_complete':i%2==0},
        'geometry':{'type':'LineString','coordinates':[[j,0] for j in range(i+2)]}} for i,identity in enumerate(ids)]}


def test_selection_deterministic_stratified_and_incomplete():
    data=catalogue();chosen=profile.selection(data,32,{'Q100'})
    assert chosen==profile.selection({'features':list(reversed(data['features']))},32,{'Q100'})
    assert [r['river_id'] for r in chosen[:8]]==profile.ANCHORS
    assert len({r['river_id'] for r in chosen})==32 and 'Q100' not in {r['river_id'] for r in chosen}
    assert {r['river_id'][0] for r in chosen}=={'Q','R','W'} and any(not r['geometry_complete'] for r in chosen)


@pytest.mark.parametrize('count',[0,7,999,True])
def test_bad_selection_size(count):
    with pytest.raises(ValueError):profile.selection(catalogue(),count,set())


def test_missing_anchor():
    data=catalogue();data['features']=data['features'][1:]
    with pytest.raises(ValueError,match='anchor'):profile.selection(data,32,set())


@pytest.mark.parametrize('fail',[False,True])
def test_rpc_trace_preserves_errors_results_and_counts(fail):
    class Session:pass
    def original(s,p,**kw):
        s._measurement_send_bytes=123;s._measurement_receive_bytes=456
        if fail:raise ValueError('failed')
        return 42
    rows=[];call=profile.traced(original,rows)
    if fail:
        with pytest.raises(ValueError):call(Session(),{'op':'call','mode':'--one'})
    else:assert call(Session(),{'op':'call','mode':'--one'})==42
    assert rows[0]['request_frame_bytes']==123 and rows[0]['response_frame_bytes']==456
    assert rows[0]['error']==('ValueError' if fail else None)
    total=profile.summarize(rows+rows)[0]
    assert total['calls']==2 and total['errors']==(2 if fail else 0) and total['request_frame_bytes']==246


def test_python_profile_serializable():
    p=cProfile.Profile();p.runcall(sum,range(1000));d=profile.python_summary(p)
    assert d['top_self'] and 'overlap' in d['interpretation'];json.dumps(d,allow_nan=False)


def test_public_files_keep_security_exclude_metrics(tmp_path):
    (tmp_path/'.well-known').mkdir();(tmp_path/'.well-known/security.txt').write_text('security')
    for name in ['manifest.json','build-metrics.json','.cache']:(tmp_path/name).write_text(name)
    assert set(profile.public_hashes(tmp_path))=={'.well-known/security.txt','manifest.json'}


@pytest.fixture
def mocked(tmp_path,monkeypatch):
    pbf=tmp_path/'input';pbf.write_bytes(b'input');worker=tmp_path/'worker';worker.write_bytes(b'worker')
    osmium=tmp_path/'osmium';osmium.write_bytes(b'osmium');selected=tmp_path/'selection.json'
    selected.write_text(json.dumps({'schema_version':1,'input':{'bytes':5,'sha256':profile.digest(pbf)},'river_ids':['Q1']}))
    from riverfahrplan import build_cache
    monkeypatch.setattr(build_cache,'generator_digest',lambda:'generator')
    monkeypatch.setattr(build_cache,'backend_fingerprint',lambda *a,**kw:{'fixture':True})
    state={'fault':None}
    def run(command,*,cwd,env,stdout,stderr):
        assert env['PYTHONPATH']==str(ROOT/'src')
        if state.get('legacy_model'): assert '--legacy-model-publication' in command
        if state.get('legacy_underground'): assert '--legacy-underground-preparation' in command
        if state.get('legacy_side_metadata'): assert '--legacy-side-metadata-preparation' in command
        output=Path(command[command.index('--output')+1]);output.mkdir(parents=True,exist_ok=True)
        warm='--incremental' in command;diagnostic='--python-profile' in command
        (output/'manifest.json').write_text('changed' if warm and state['fault']=='output' else 'same')
        summary={'rendered_rivers':1,'reused_rivers':int(warm and state['fault']!='cache'),'failed_rivers':0}
        (output/'build-report.json').write_text(json.dumps({'summary':summary,'rivers':[]}))
        rivers = [] if warm else [{'native_model_batch': {'publication_records': {
            'bytes': 100, 'chunks': 3, 'counts': {'node_ids': 2, 'way_ids': 1, 'relation_ids': 3}}}}
            for _ in range(state.get('publication_files', 0))]
        for index, river in enumerate(rivers):
            river.update(wikidata_id=f'Q{index+1}', status='ok')
            river['native_model_batch'].update(batch=index//4+1,
                phase_seconds={'features':index+0.25, 'result':0.125})
        (output/'build-metrics.json').write_text(json.dumps({'rivers':rivers[:100]}))
        (output/'build-metrics-details.json.gz').write_bytes(gzip.compress(json.dumps({'rivers':rivers}).encode()))
        value={'exit_code':0,'all_workers_exited':state['fault']!='worker',
            'memory':{'guard_triggered':state['fault']=='guard','peak_rss_bytes':100},
            'cli_seconds':10000 if diagnostic else 5 if warm else 10,'rpc_by_operation':[],'all_rpc_operations':[]}
        if diagnostic:value['python_profile']={'top_self':[]}
        profile.save(command[command.index('--measurement')+1],value)
        return subprocess.CompletedProcess(command,0)
    monkeypatch.setattr(profile.subprocess,'run',run)
    report=tmp_path/'report.json';work=tmp_path/'work'
    args=['--pbf-input',str(pbf),'--rust-command',str(worker),'--osmium-command',str(osmium),
        '--selection',str(selected),'--work-dir',str(work),'--report',str(report),'--runs','2']
    return args,report,work,state,selected


def test_cache_pairs_exclude_diagnostic_from_medians(mocked):
    args,report,_,_,_=mocked;assert profile.main([*args,'--with-python-profile'])==0
    d=json.loads(report.read_text());assert d['completed'] and len(d['runs'])==5
    assert d['medians']['fresh']['cli_seconds']==10 and d['medians']['incremental']['cli_seconds']==5
    assert [r['summary']['reused_rivers'] for r in d['runs']]==[0,1,0,1,0]
    for row in d['runs']:
        raw=zlib.decompress(base64.b64decode(row['trace_zlib_base64']))
        assert profile.hashlib.sha256(raw).hexdigest()==row['trace_sha256']


def test_model_publication_control_reaches_child_and_report(mocked):
    args,report,_,state,_=mocked;state['legacy_model']=True
    assert profile.main([*args,'--legacy-model-publication'])==0
    assert json.loads(report.read_text())['model_publication']=='legacy-full-model'


def test_underground_control_reaches_child_and_report(mocked):
    args,report,_,state,_=mocked;state['legacy_underground']=True
    assert profile.main([*args,'--legacy-underground-preparation'])==0
    assert json.loads(report.read_text())['underground_preparation']=='per-query'


def test_side_metadata_control_reaches_child_and_report(mocked):
    args,report,_,state,_=mocked;state['legacy_side_metadata']=True
    assert profile.main([*args,'--legacy-side-metadata-preparation'])==0
    assert json.loads(report.read_text())['side_metadata_preparation']=='per-group'


def test_handoff_bytes_include_files_outside_top_100(mocked):
    args,report,_,state,_=mocked;state['publication_files']=101
    assert profile.main(args)==0
    runs=json.loads(report.read_text())['runs']
    for row in runs:
        value=row['publication_record_files'];count=0 if row['mode']=='incremental' else 101
        assert value['files']==count and value['bytes']==100*count and value['chunks']==3*count
        assert value['counts']=={'node_ids':2*count,'way_ids':count,'relation_ids':3*count}
        phases=row['native_model_phases']
        assert phases['jobs']==count and len(phases['rivers'])==count
        if count:
            assert phases['by_phase'][0]==dict(phase='features', jobs=101,
                summed_seconds=5075.25, median_seconds=50.25,
                max_seconds=100.25, slowest_river_id='Q101')
            assert phases['rivers'][-1]['phase_seconds']['features']==100.25
        else:
            assert phases['by_phase']==[]


def test_native_phases_keep_partial_failures_unknown_phases_and_ties():
    rivers=[{'wikidata_id':'Q2','status':'error', 'native_model_batch':{
        'batch':1, 'phase_seconds':{'selection':0.5, 'future_phase':2}}},
        {'wikidata_id':'Q1','status':'ok', 'native_model_batch':{
        'batch':1, 'phase_seconds':{'selection':0.5, 'features':0}}},
        {'wikidata_id':'Q3','status':'ok','reused':True}]
    phases=profile.native_model_phases(rivers)
    assert phases['jobs']==2 and phases['rivers'][0]['status']=='error'
    assert [r['phase'] for r in phases['by_phase']]==['future_phase','selection','features']
    assert phases['by_phase'][0]['jobs']==1
    assert phases['by_phase'][1]['slowest_river_id']=='Q1'
    assert phases['rivers'][0]['phase_seconds']=={'selection':0.5,'future_phase':2}


@pytest.mark.parametrize('timings',[None, [], {'features':True}, {'features':-1},
    {'features':float('nan')}, {'features':float('inf')}, {'features':'1'}, {'':1}])
def test_native_phases_reject_invalid_timings(timings):
    with pytest.raises(ValueError,match='native model phase timings'):
        profile.native_model_phases([{'wikidata_id':'Q1','status':'ok',
            'native_model_batch':{'batch':1,'phase_seconds':timings}}])


@pytest.mark.parametrize('fault',['output','cache','worker','guard'])
def test_failed_profile_never_reports_completed(mocked,fault):
    args,report,_,state,_=mocked;state['fault']=fault
    with pytest.raises(ValueError):profile.main(args)
    assert not json.loads(report.read_text())['completed']


@pytest.mark.parametrize('ids',[[],['Q1','Q1'],['../bad'],[1]])
def test_invalid_selection_creates_no_work_directory(mocked,ids):
    args,_,work,_,path=mocked;d=json.loads(path.read_text());d['river_ids']=ids;path.write_text(json.dumps(d))
    with pytest.raises(ValueError):profile.main(args)
    assert not work.exists()


def test_existing_work_directory_preserved(mocked):
    args,_,work,_,_=mocked;work.mkdir();(work/'keep').write_text('keep')
    with pytest.raises(FileExistsError):profile.main(args)
    assert (work/'keep').read_text()=='keep'


from test_graph_rust import worker,osmium,pbf_fixtures,reference


@pytest.mark.parametrize('legacy_underground',[False,True])
@pytest.mark.parametrize('legacy_side_metadata',[False,True])
def test_real_native_fresh_cache_and_diagnostic_match(worker,osmium,tmp_path,legacy_underground,legacy_side_metadata):
    _,filename,identity,old=reference.CASES[0]
    pbf=pbf_fixtures.make_pbf(reference.load_case(filename,old).to_overpass_json(),tmp_path/'input.pbf',osmium)
    selection=tmp_path/'selection.json';selection.write_text(json.dumps({'schema_version':1,
        'input':{'bytes':pbf.stat().st_size,'sha256':profile.digest(pbf)},'river_ids':[identity]}))
    report=tmp_path/'report.json'
    assert profile.main(['--pbf-input',str(pbf),'--rust-command',worker,'--osmium-command',osmium,
        '--selection',str(selection),'--work-dir',str(tmp_path/'work'),'--report',str(report),
        '--runs','1','--with-python-profile',
        *(['--legacy-underground-preparation'] if legacy_underground else []),
        *(['--legacy-side-metadata-preparation'] if legacy_side_metadata else [])])==0
    d=json.loads(report.read_text());assert d['completed'] and len(d['runs'])==3
    assert d['underground_preparation']==('per-query' if legacy_underground else 'per-river')
    assert d['side_metadata_preparation']==('per-group' if legacy_side_metadata else 'per-river')
    assert all(r['public_bytes_equal'] for r in d['runs']) and d['runs'][1]['summary']['reused_rivers']==1
    assert d['runs'][2]['python_profile']['top_self']
    for row in d['runs']:
        phases=row['native_model_phases']
        assert phases['jobs']==(0 if row['mode']=='incremental' else 1)
        if phases['jobs']:
            assert phases['rivers'][0]['river_id']==identity
            assert phases['rivers'][0]['status']=='ok'
            assert {'start','features','connections','transfers','side_networks',
                'branches','finalize','qa','result'} <= {r['phase'] for r in phases['by_phase']}
    for row in d['runs']:
        trace=json.loads(zlib.decompress(base64.b64decode(row['trace_zlib_base64'])))
        assert trace['all_workers_exited'] and trace['all_rpc_operations']
        assert any(r['request_frame_bytes'] for r in trace['all_rpc_operations'])
