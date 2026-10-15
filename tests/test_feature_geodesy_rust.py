"""Raw native feature segments use the exact selected PROJ runtime."""
from copy import deepcopy
import json
import subprocess
from types import SimpleNamespace
import pytest
from riverfahrplan import crossings, structure_events, passages, graph_rust
from riverfahrplan.graph import GEOD, build_graph
from riverfahrplan.hydrology import build_river_model
from test_crossings_rust import synthetic as crossing_case
from test_structure_events_rust import synthetic as structure_case
from test_side_point_events_rust import side_data
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference


def capture(kind,monkeypatch):
    records=[]
    def run(command,mode,request,*a,**kw):records.append(deepcopy(request));return []
    if kind=='crossings':
        d,p,dist,main=crossing_case();monkeypatch.setattr(graph_rust,'_run',run)
        crossings.find_crossings(d,p,dist,main,backend='rust',rust_command='unused')
    else:
        d,p,dist,nodes,water=structure_case();monkeypatch.setattr(structure_events,'_run',run)
        structure_events.project_events(d,p,dist,nodes,water,backend='rust',rust_command='unused')
    return records[0]


@pytest.mark.parametrize('kind',['crossings','structure-events'])
def test_raw_metrics_equal_legacy_exact_metrics(kind,worker,monkeypatch):
    r=capture(kind,monkeypatch);assert all('length_m' not in s for s in r['segments'])
    old=deepcopy(r);old.pop('geodesic_runtime');old['schema_version']=14 if kind=='crossings' else 15
    coords={n['id']:(n['lon'],n['lat']) for n in old['nodes']}
    for s in old['segments']:s['length_m']=abs(GEOD.inv(*coords[s['nodes'][0]],*coords[s['nodes'][1]])[2])
    def invoke(payload):
        result=subprocess.run([str(worker),'--'+kind],input=json.dumps(payload),text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        return json.loads(result.stdout)
    assert invoke(r)==invoke(old)


@pytest.mark.parametrize('kind',['crossings','structure-events'])
@pytest.mark.parametrize('change',['missing','library','version','length','duplicate','endpoint','extra_runtime','legacy_runtime'])
def test_strict_runtime_and_segment_contract(kind,change,worker,monkeypatch):
    r=capture(kind,monkeypatch)
    if change=='missing':del r['geodesic_runtime']
    if change=='library':r['geodesic_runtime']['library']='/missing/proj.so'
    if change=='version':r['geodesic_runtime']['version']='9.0.0'
    if change=='length':r['segments'][0]['length_m']=1.
    if change=='duplicate':r['nodes'].append(r['nodes'][0])
    if change=='endpoint':r['segments'][0]['nodes'][0]=999999
    if change=='extra_runtime':r['geodesic_runtime']['extra']=1
    if change=='legacy_runtime':r['schema_version']=14 if kind=='crossings' else 15
    result=subprocess.run([str(worker),'--'+kind],input=json.dumps(r),text=True,capture_output=True)
    assert result.returncode!=0 and not result.stdout


@pytest.mark.parametrize('fork',[False,True])
def test_full_side_model_without_python_geodesic_inverse(fork,worker,monkeypatch):
    d=side_data(fork);g=build_graph(d,'QTEST');expected=build_river_model(d,g,'QTEST').as_dict()
    def forbidden(*a,**kw):raise AssertionError('Python feature geodesic inverse executed')
    monkeypatch.setattr(crossings,'GEOD',SimpleNamespace(inv=forbidden));monkeypatch.setattr(passages,'GEOD',SimpleNamespace(inv=forbidden))
    actual=build_river_model(d,g,'QTEST',structure_backend='rust',crossings_backend='rust',rust_command=worker)
    assert actual.as_dict()==expected


@pytest.mark.parametrize('name,filename,rid,old',reference.CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_frozen_models(name,filename,rid,old,backend,worker):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    expected=json.loads((fixtures.ROOT/'tests/fixtures/graph_reference.json').read_text())['cases'][name]['output']
    actual=reference.snapshot(d,rid,structure_backend=backend,crossings_backend=backend,rust_command=worker)
    assert reference.differences(expected,actual)==[]
