"""Persistent native transport, retained PBF state and complete pipeline parity."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from flussdiagramme.worker_session import RustWorkerSession
from flussdiagramme import worker_session, river_render_plan_rust as plans
import native_test_api as svg
from native_test_api import build_graph
from flussdiagramme.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from test_graph_rust import worker, osmium, pbf_fixtures, reference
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

@pytest.mark.skipif(os.name != 'posix', reason='process group lifecycle')
@pytest.mark.parametrize('returncode', [0, 1, None])
def test_abort_group_permission_error_only_ignored_after_exit(monkeypatch, returncode):
    from unittest.mock import Mock

    process = Mock(pid=1234)
    process.poll.return_value = returncode
    session = Mock(owner=os.getpid(), process=process)
    kill_group = Mock(side_effect=PermissionError('group signal denied'))
    monkeypatch.setattr(os, 'killpg', kill_group)
    if returncode is None:
        with pytest.raises(PermissionError, match='group signal denied'):
            RustWorkerSession._abort(session)
    else:
        RustWorkerSession._abort(session)
    kill_group.assert_called_once_with(process.pid, worker_session.signal.SIGKILL)
    assert session._closed is True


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
