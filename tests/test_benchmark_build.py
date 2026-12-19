"""The benchmark launches only isolated native builds and verifies inputs."""
import importlib.util
import json
from pathlib import Path
import subprocess
import pytest

SPEC=importlib.util.spec_from_file_location('benchmark',Path(__file__).parents[1]/'scripts/benchmark-build.py')
benchmark=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(benchmark)

@pytest.fixture
def setup(tmp_path,monkeypatch):
    pbf=tmp_path/'input.pbf';pbf.write_bytes(b'input')
    worker=tmp_path/'worker';worker.write_text('#!/bin/sh\nexit 0\n');worker.chmod(0o700)
    runtime=tmp_path/'runtime.json';runtime.write_text('{}')
    output=tmp_path/'measurements';calls=[]
    def run(command,**options):
        calls.append(command)
        output=Path(command[command.index('--output')+1]);(output/'site').mkdir(parents=True)
        (output/'build-report.json').write_text('{"completed":true}')
        (output/'site/manifest.json').write_text('{"rivers":[]}')
        return subprocess.CompletedProcess(command,0)
    monkeypatch.setattr(benchmark.subprocess,'run',run)
    args=['--pbf-input',str(pbf),'--rust-command',str(worker),'--work-dir',str(output),'--runtime-config',str(runtime)]
    return pbf,worker,output,calls,args

def test_native_runs_are_isolated_and_inputs_verified(setup):
    pbf,worker,output,calls,args=setup
    assert benchmark.main(args)==0
    report=json.loads((output/'benchmark.json').read_text())
    assert report['status']=='complete' and report['inputs_verified']
    assert report['engine']=='rust' and len(calls)==3
    assert len({c[c.index('--output')+1] for c in calls})==3
    assert all(c[2]=='flussdiagramme.regional_cli' for c in calls)
    assert all('--model-backend' not in c and '--regional-backend' not in c for c in calls)
    assert report['inputs'][0]['sha256']==benchmark.file_digest(pbf)

@pytest.mark.parametrize('change',['existing','missing','duplicate'])
def test_invalid_inputs_preserve_existing_output(setup,change):
    pbf,worker,output,calls,args=setup
    if change=='existing':output.mkdir();(output/'keep').write_text('keep')
    if change=='missing':pbf.unlink()
    if change=='duplicate':args+=['--pbf-input',str(pbf)]
    assert benchmark.main(args)==1
    assert not calls
    if change=='existing':assert (output/'keep').read_text()=='keep' and not (output/'benchmark.json').exists()

@pytest.mark.parametrize('change',['input','worker','exit'])
def test_changed_inputs_or_failed_build_are_not_accepted(setup,monkeypatch,change):
    pbf,worker,output,calls,args=setup
    def run(command,**options):
        calls.append(command)
        if change=='exit':raise subprocess.CalledProcessError(1,command)
        (pbf if change=='input' else worker).write_bytes(b'changed')
        output=Path(command[command.index('--output')+1]);(output/'site').mkdir(parents=True)
        (output/'build-report.json').write_text('{"completed":true}')
        (output/'site/manifest.json').write_text('{"rivers":[]}')
    monkeypatch.setattr(benchmark.subprocess,'run',run)
    assert benchmark.main(args)==1 and len(calls)==1
    assert json.loads((output/'benchmark.json').read_text())['status']=='failed'

def test_default_selection_is_small_and_full_is_explicit(setup):
    pbf,worker,output,calls,args=setup
    assert benchmark.main([*args,'--runs','1'])==0
    command=calls[0]
    assert [command[i+1] for i,arg in enumerate(command) if arg=='--wikidata-id']==['Q1644','Q701512','Q89992007']
