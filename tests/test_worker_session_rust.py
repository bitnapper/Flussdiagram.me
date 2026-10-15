"""Persistent native transport, retained PBF state and complete pipeline parity."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan import worker_session,pipeline,svg_renderer as svg,river_render_plan_rust as plans
from riverfahrplan.graph import build_graph
from riverfahrplan.graph_rust import _decode,assert_graph_equivalent
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT,reference
from test_terminal_svg_rust import model_for
from test_river_render_plan_rust import options


def test_retained_values_limits_and_error_recovery(worker):
    with RustWorkerSession(worker,cache_limit_bytes=128) as session:
        pid=session.stats()['pid']
        info=session.put('state',{'text':'東京 🦕','value':[1,2]})
        assert info['bytes']==len(json.dumps(session.get('state'),ensure_ascii=False,separators=(',',':')).encode())
        with pytest.raises(ValueError,match='limit'):session.put('large','x'*1000)
        with pytest.raises(ValueError,match='unsupported'):session.call('--not-supported',{})
        assert session.get('state')=={'text':'東京 🦕','value':[1,2]} and session.stats()['pid']==pid
        assert session.drop('state')=={'dropped':True}
        assert session.drop('state')=={'dropped':False}
        assert session.stats()['retained_json_bytes']==0
    assert session.process.poll()==0
    with pytest.raises(ValueError,match='closed'):session.stats()


@pytest.mark.parametrize('preset',['compact','wide','metro'])
def test_native_retained_requests_and_results(worker,preset):
    packet=plans.packet(model_for('formation_many'),svg.SVG_LAYOUT_PRESETS[preset],options())
    with RustWorkerSession(worker) as session:
        session.put('request',packet)
        saved=session.call('--river-render-plan',None,bindings=[{'source':'request','target':''}],save_as='plan',return_result=False)
        assert set(saved)=={'retained'} and saved['retained']['key']=='plan'
        assert session.get('plan')['visible_events']==[]
        with pytest.raises(ValueError,match='pointer'):
            session.call('--river-render-plan',{},bindings=[{'source':'plan','pointer':'/missing','target':''}])
        assert session.call('--river-render-plan',packet)['result']==session.get('plan')
        assert session.stats()['retained_values']==2


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_complete_pipeline_uses_one_native_process(name,filename,identity,old,backend,worker,monkeypatch,tmp_path):
    data=reference.load_case(filename,old);a,b=tmp_path/'python',tmp_path/backend;a.mkdir();b.mkdir()
    pipeline.process(identity,data,a/'river.json',a/'river.svg',geojson_path=a/'river.geojson')
    started=[];original=worker_session.subprocess.Popen
    def recording(argv,*args,**kwargs):
        if '--serve' in argv:started.append(argv)
        return original(argv,*args,**kwargs)
    monkeypatch.setattr(worker_session.subprocess,'Popen',recording)
    pipeline.process(identity,data,b/'river.json',b/'river.svg',geojson_path=b/'river.geojson',model_backend=backend,rust_command=worker)
    assert len(started)==1
    for name in ['river.json','river.svg','river.geojson']:assert (a/name).read_bytes()==(b/name).read_bytes()


@pytest.mark.parametrize('filename,identity',[
 ('simple_river.json','QTEST'),('multiway_side_stream.json','QTEST'),('multiway_side_stream.json','R901'),
 ('rhumekanal_terminal_connections.json','Q141637948'),('muehlengraben_terminal_and_lake.json','Q89992007'),('graph_contract_edges.json','R100')])
def test_retained_native_pbf_builds_graph_without_dataset_json(filename,identity,worker,osmium,tmp_path):
    path=pbf_fixtures.make_pbf(json.loads((ROOT/'tests/fixtures'/filename).read_text()),tmp_path/'input.pbf',osmium)
    data=load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS);expected=build_graph(data,identity)
    with RustWorkerSession(worker) as session:
        result=session.import_pbf('region',[path],osmium_command=osmium)
        assert set(result)=={'key','dataset_counts','estimated_bytes'}
        assert result['dataset_counts']['nodes']==len(data.nodes) and result['estimated_bytes']>0
        pid=session.stats()['pid']
        for _ in range(2):
            response=session.dataset_graph('region',identity,save_as='graph',return_result=False)
            assert set(response)=={'retained'}
            assert_graph_equivalent(expected,_decode(session.get('graph')))
        assert session.stats()['pid']==pid and session.stats()['retained_datasets']==1
        with pytest.raises(ValueError,match='dataset'):session.put('region',{})
        session.drop('region')
        assert session.stats()['retained_dataset_estimated_bytes']==0
        with pytest.raises(ValueError,match='unknown'):session.dataset_graph('region',identity)


def test_calls_from_threads_are_serialized(worker):
    with RustWorkerSession(worker) as session:
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:session.stats()['pid'],range(20)))
        assert len(set(results))==1


def fake_worker(tmp_path,body):
    path=tmp_path/'fake.py';path.write_text('import sys,json,time,subprocess,os\n'+body)
    return [sys.executable,str(path)]


@pytest.mark.parametrize('failure',['schema','id','extra','malformed','large','exit'])
def test_invalid_responses_close_session(failure,tmp_path):
    body="for line in sys.stdin:\n frame=json.loads(line)\n response={'schema_version':1,'id':frame['id'],'result':{}}\n"
    changes={'schema':" response['schema_version']=True\n",'id':" response['id']+=1\n",'extra':" response['extra']=0\n",'malformed':" print('not-json',flush=True);continue\n",'large':" response['result']='x'*2000\n",'exit':" sys.exit(0)\n"}
    with RustWorkerSession(fake_worker(tmp_path,body+changes[failure]+' print(json.dumps(response),flush=True)\n'),response_limit_bytes=1024) as session:
        with pytest.raises(ValueError):session.stats()
        with pytest.raises(ValueError,match='closed'):session.stats()
    assert session.process.poll() is not None


@pytest.mark.skipif(os.name!='posix',reason='process group lifecycle')
def test_timeout_terminates_worker_and_child(tmp_path):
    child_file=tmp_path/'child.pid'
    command=fake_worker(tmp_path,"child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\nopen("+repr(str(child_file))+",'w').write(str(child.pid))\ntime.sleep(60)\n")
    with RustWorkerSession(command) as session:
        with pytest.raises(ValueError,match='timed out'):session.operation({'op':'stats'},timeout=.5)
        assert session.process.poll() is not None
        child=int(child_file.read_text())
        for _ in range(50):
            stat=Path(f'/proc/{child}/stat')
            if not stat.exists() or stat.read_text().split()[2]=='Z':break
            time.sleep(.01)
        else:pytest.fail('worker child is still running')


def test_native_session_rejects_reuse_after_fork(worker,monkeypatch):
    with RustWorkerSession(worker) as session:
        original=os.getpid
        with monkeypatch.context() as patch:
            patch.setattr(worker_session.os,'getpid',lambda:original()+1)
            with pytest.raises(ValueError,match='fork'):session.stats()
        assert session.stats()['pid']>0


@pytest.mark.parametrize('failure',['schema','boolean','extra','missing','mode','malformed','order'])
def test_native_frame_errors_keep_protocol_synchronized(failure,worker):
    first={'schema_version':1,'id':1,'operation':{'op':'stats'}};bad={'schema_version':1,'id':2,'operation':{'op':'stats'}}
    if failure=='schema':bad['schema_version']=2
    if failure=='boolean':bad['id']=True
    if failure=='extra':bad['operation']['unexpected']=1
    if failure=='missing':bad.pop('id')
    if failure=='mode':bad['operation']={'op':'call','mode':'--unknown','request':{},'save_as':None,'return_result':True}
    if failure=='order':bad['id']=1
    lines=[json.dumps(first),'invalid-json' if failure=='malformed' else json.dumps(bad),json.dumps({'schema_version':1,'id':3,'operation':{'op':'stats'}}),json.dumps({'schema_version':1,'id':4,'operation':{'op':'shutdown'}})]
    result=subprocess.run([worker,'--serve'],input='\n'.join(lines)+'\n',text=True,capture_output=True,timeout=10)
    assert result.returncode==0,result.stderr
    responses=[json.loads(line) for line in result.stdout.splitlines()]
    assert len(responses)==4 and 'error' in responses[1]
    assert responses[0]['result']['pid']==responses[2]['result']['pid'] and responses[2]['id']==3
    assert responses[3]['result']=={'shutdown':True}
