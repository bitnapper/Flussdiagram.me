"""Smaller typed transport must preserve exact legacy JSON and atomic writes."""
import json
import math
import random
import struct

import pytest

from riverfahrplan import json_writer_rust as writer
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker


def values():
    rng=random.Random(83)
    numbers=[0,1,-1,2**200,-2**200,0.,-0.,1e-5,1e-4,1e15,1e16,5e-324]
    for _ in range(5000):
        value=struct.unpack('!d',rng.getrandbits(64).to_bytes(8,'big'))[0]
        if math.isfinite(value):numbers.append(value)
    return {'z':'Straße 🦦\n\"\\','a':numbers,'empty':{},'array':[],
            'keys':{None:'null',False:'false',7:'int',1e-5:'float'},'tuple':(None,True,False)}


@pytest.mark.parametrize('newline',[False,True])
@pytest.mark.parametrize('backend',['rust','compare'])
def test_compact_and_legacy_writers_are_byte_equal(newline,backend,worker,tmp_path):
    value=values()
    expected=(json.dumps(value,ensure_ascii=False,separators=(',',':'))+('\n' if newline else '')).encode()
    with RustWorkerSession(worker) as session:
        actual=writer.write_json(value,tmp_path/'new.json',backend=backend,rust_command=session,newline=newline)
        legacy=tmp_path/'old.json'
        session.call('--ordered-json',{'schema_version':52,'value':writer.ordered(value),
            'output_path':str(legacy),'newline':newline})
        compact=tmp_path/'compact.json'
        session.call('--compact-ordered-json',{'schema_version':83,'value':writer.ordered(value,compact=True),
            'output_path':str(compact),'newline':newline})
        assert actual.read_bytes()==compact.read_bytes()==legacy.read_bytes()==expected
        assert len(json.dumps(writer.ordered(value,compact=True))) < .7*len(json.dumps(writer.ordered(value)))


@pytest.mark.parametrize('value',[float('nan'),float('inf'),{float('inf'):'x'},set(),{(1,2):'bad'}])
def test_invalid_python_values_do_not_replace_existing_file(value,worker,tmp_path):
    target=tmp_path/'keep.json';target.write_bytes(b'keep')
    with pytest.raises((ValueError,TypeError)):
        writer.write_json(value,target,backend='rust',rust_command=worker)
    assert target.read_bytes()==b'keep'


@pytest.mark.parametrize('corruption',['schema','tag','int','pair','response','timeout'])
def test_bad_transport_or_response_preserves_artifact(corruption,worker,tmp_path,monkeypatch):
    target=tmp_path/'keep.json';target.write_bytes(b'keep')
    original=writer._run
    def corrupt(command,flag,request,timeout,*,decoder):
        if corruption=='schema':request['schema_version']=52
        elif corruption=='tag':request['json']='{bad:1}'
        elif corruption=='int':request['json']='01'
        elif corruption=='pair':request['json']='{"x":}'
        if corruption in {'response','timeout'}:
            result=original(command,flag,request,timeout,decoder=decoder)
            if corruption=='timeout':raise ValueError('late timeout')
            return decoder({})
        return original(command,flag,request,timeout,decoder=decoder)
    monkeypatch.setattr(writer,'_run',corrupt)
    with pytest.raises(ValueError):writer.write_json(values(),target,backend='rust',rust_command=worker)
    assert target.read_bytes()==b'keep'
    assert not list(tmp_path.glob('.riverfahrplan-*'))
