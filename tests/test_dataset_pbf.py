"""Native import proof includes all tags, object order and downstream graph/model."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from riverfahrplan.catalogue_rust import write_pbf_rust_dataset
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import BOUNDARY_FILTER_EXPRESSIONS, REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset

# Reuse the real PBF fixture converter, not a second PBF writer implementation.
SPEC=importlib.util.spec_from_file_location('pbf_fixtures',Path(__file__).with_name('test_catalogue_pbf.py'))
pbf_fixtures=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(pbf_fixtures)
FIXTURES=Path(__file__).parent/'fixtures'


@pytest.fixture
def native_tools():
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    osmium=os.environ.get('RIVERFAHRPLAN_TEST_OSMIUM_COMMAND') or shutil.which('osmium')
    if not worker or not osmium: pytest.skip('optional Rust worker and osmium required')
    return str(Path(worker).resolve()),str(Path(osmium).resolve())


def normalized(dataset):
    return {'schema_version':1,
        'nodes':[{'id':n.osm_id,'lon':n.lon,'lat':n.lat,'tags':n.tags} for n in dataset.nodes.values()],
        'ways':[{'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags} for w in dataset.ways.values()],
        'relations':[{'id':r.osm_id,'tags':r.tags,'members':r.members} for r in dataset.relations.values()]}


def restored(value):
    elements=[]
    for kind,key in [('node','nodes'),('way','ways'),('relation','relations')]:
        elements.extend({'type':kind,**record} for record in value[key])
    dataset=OsmDataset();dataset.merge_json({'elements':elements})
    return dataset


def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False)


@pytest.mark.parametrize('fixture,river_id',[
    ('simple_river.json','QTEST'),
    ('multiway_side_stream.json','QTEST'),
    ('multiway_side_stream.json','R901'),
    ('muehlengraben_terminal_and_lake.json','Q89992007'),
    ('rhumekanal_terminal_connections.json','Q141637948'),
    ('graph_contract_edges.json','R100'),
])
def test_native_dataset_preserves_objects_graph_order_and_hydrology(fixture,river_id,native_tools,tmp_path):
    worker,osmium=native_tools
    source=pbf_fixtures.make_pbf(json.loads((FIXTURES/fixture).read_text()),tmp_path/'input.osm.pbf',osmium)
    expected=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    target=tmp_path/'dataset.json'
    result=write_pbf_rust_dataset([source],target,command=worker,osmium_command=osmium)
    output=json.loads(target.read_text())
    assert canonical(output)==canonical(normalized(expected))
    assert result['dataset_counts']=={key:len(output[key]) for key in ('nodes','ways','relations')}
    reference_spec=importlib.util.spec_from_file_location('dataset_graph_reference',Path(__file__).parents[1]/'scripts/check-graph-reference.py')
    reference=importlib.util.module_from_spec(reference_spec);reference_spec.loader.exec_module(reference)
    # Every list (including graph insertion order, source/mouth, main path,
    # branches and events) and every numeric value must agree exactly.
    assert canonical(reference.snapshot(restored(output),river_id))==canonical(reference.snapshot(expected,river_id))
    assert not list(tmp_path.glob('dataset-pbf-*'))


def test_overlapping_extracts_replace_tags_and_keep_first_object_positions(native_tools,tmp_path):
    worker,osmium=native_tools
    first={'elements':[
        {'type':'node','id':20,'lon':10.5326753,'lat':51.7645905,'tags':{'name':'Schacht','man_made':'mineshaft','mineshaft_type':'air','disused':'yes'}},
        {'type':'node','id':21,'lon':10.533,'lat':51.765,'tags':{'waterway':'weir'}},
        {'type':'way','id':30,'nodes':[20,21],'tags':{'waterway':'canal','tunnel':'yes','name':'Straße'}},
        {'type':'relation','id':40,'tags':{'type':'waterway','name':'Kanal'},'members':[
            {'type':'way','ref':30,'role':'main_stream'},
            {'type':'node','ref':20,'role':'spring'},
            {'type':'way','ref':30,'role':'side_stream'}]},
    ]}
    second={'elements':[
        {'type':'node','id':1,'lon':10.531,'lat':51.764,'tags':{'natural':'spring'}},
        {'type':'node','id':20,'lon':10.5326754,'lat':51.7645906},
        {'type':'way','id':2,'nodes':[1,20],'tags':{'waterway':'stream','name':'Zulauf'}},
        {'type':'way','id':30,'nodes':[1,20],'tags':{'waterway':'canal','name':'Neuer Name'}},
        {'type':'relation','id':40,'tags':{'type':'waterway','name':'Neu'},'members':[
            {'type':'way','ref':2,'role':'tributary'},
            {'type':'way','ref':30,'role':'main_stream'}]},
    ]}
    a=pbf_fixtures.make_pbf(first,tmp_path/'a.osm.pbf',osmium)
    b=pbf_fixtures.make_pbf(second,tmp_path/'b.osm.pbf',osmium)
    for index,paths in enumerate([[a,b],[b,a]]):
        expected=OsmDataset()
        for source in paths: expected.merge_dataset(load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS))
        target=tmp_path/f'dataset-{index}.json'
        write_pbf_rust_dataset(paths,target,command=worker,osmium_command=osmium)
        output=json.loads(target.read_text())
        assert canonical(output)==canonical(normalized(expected))
        assert [w['id'] for w in output['ways']]==list(expected.ways)
    # In [a,b], the old node tags and tunnel tag must disappear, while old
    # objects stay ahead of newly inserted lower IDs. No global ID sorting.
    output=json.loads((tmp_path/'dataset-0.json').read_text())
    assert next(n for n in output['nodes'] if n['id']==20)['tags']=={}
    assert [w['id'] for w in output['ways']]==[30,2]
    assert 'tunnel' not in output['ways'][0]['tags']


def test_boundary_selection_preserves_relation_roles(native_tools,tmp_path):
    worker,osmium=native_tools
    data={'elements':[
        {'type':'node','id':1,'lon':10,'lat':51},
        {'type':'node','id':2,'lon':10.1,'lat':51},
        {'type':'node','id':3,'lon':10.1,'lat':51.1},
        {'type':'way','id':10,'nodes':[1,2,3,1]},
        {'type':'relation','id':20,'tags':{'type':'boundary','boundary':'protected_area','name':'Schutzgebiet'},
         'members':[{'type':'way','ref':10,'role':'outer'}]},
    ]}
    source=pbf_fixtures.make_pbf(data,tmp_path/'boundary.osm.pbf',osmium)
    expected=load_pbf_dataset(source,osmium,BOUNDARY_FILTER_EXPRESSIONS)
    target=tmp_path/'dataset.json'
    write_pbf_rust_dataset([source],target,command=worker,osmium_command=osmium,filters=BOUNDARY_FILTER_EXPRESSIONS)
    assert canonical(json.loads(target.read_text()))==canonical(normalized(expected))


def test_corrupt_dataset_input_and_existing_output_are_not_published(native_tools,tmp_path):
    worker,osmium=native_tools
    source=tmp_path/'broken.pbf';source.write_bytes(b'not a PBF')
    target=tmp_path/'dataset.json'
    with pytest.raises(ValueError,match='Rust-PBF-Datensatz'):
        write_pbf_rust_dataset([source],target,command=worker,osmium_command=osmium)
    assert not target.exists() and not list(tmp_path.glob('dataset-pbf-*'))
    target.write_text('previous')
    with pytest.raises(ValueError,match='existiert bereits'):
        write_pbf_rust_dataset([source],target,command=worker,osmium_command=osmium)
    assert target.read_text()=='previous'


def test_dataset_timeout_stops_children_and_cleans_output(tmp_path):
    import sys
    if sys.platform!='linux': pytest.skip('Linux /proc required')
    pidfile=tmp_path/'child.pid'
    child_code='from pathlib import Path; import time; '+f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)'
    worker=tmp_path/'worker'
    worker.write_text('#!'+sys.executable+'\nimport sys,subprocess\nsys.stdin.read()\n'+
        f'child=subprocess.Popen([sys.executable,"-c",{child_code!r}])\nchild.wait()\n')
    worker.chmod(0o700)
    source=tmp_path/'input.pbf';source.write_bytes(b'fixture')
    target=tmp_path/'dataset.json'
    with pytest.raises(ValueError,match='Rust-PBF-Datensatz'):
        write_pbf_rust_dataset([source],target,command=worker,timeout=1)
    assert not target.exists() and not list(tmp_path.glob('dataset-pbf-*'))
    stat=Path('/proc')/pidfile.read_text()/'stat'
    try:
        state = stat.read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, 'Z'}


@pytest.mark.parametrize('failure',['version','counts','bytes','json','exit'])
def test_invalid_dataset_confirmation_is_not_published(tmp_path,monkeypatch,failure):
    from types import SimpleNamespace
    import riverfahrplan.catalogue_rust as rust
    source=tmp_path/'input.pbf';source.write_bytes(b'fixture')
    target=tmp_path/'dataset.json'
    def run(command,mode,temporary,encoded,timeout,label):
        assert mode=='--pbf-dataset-output'
        assert json.loads(encoded)['schema_version']==5
        temporary.write_text('{}')
        response={'schema_version':1,'bytes':2,'dataset_counts':{'nodes':0,'ways':0,'relations':0}}
        if failure=='version': response['schema_version']=2
        if failure=='counts': response['dataset_counts']['nodes']=True
        if failure=='bytes': response['bytes']=100
        return SimpleNamespace(returncode=7 if failure=='exit' else 0),\
            'not json' if failure=='json' else json.dumps(response),'worker failed'
    monkeypatch.setattr(rust,'_run_pbf_worker',run)
    with pytest.raises(ValueError,match='Rust-PBF-Datensatz'):
        write_pbf_rust_dataset([source],target,command='worker')
    assert not target.exists() and not list(tmp_path.glob('dataset-pbf-*'))


def test_native_dataset_rejects_protocol_versions_before_import(native_tools,tmp_path):
    worker,_=native_tools
    target=tmp_path/'dataset.json'
    response=subprocess.run([worker,'--pbf-dataset-output',str(target)],input=json.dumps({
        'schema_version':4,'paths':['missing.pbf'],'osmium_command':'unused','filters':['w/waterway']}),
        text=True,capture_output=True,timeout=5)
    assert response.returncode!=0 and 'schema_version 5' in response.stderr
    assert not target.exists()
