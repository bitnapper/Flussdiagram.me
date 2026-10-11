import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.catalogue_rust import write_pbf_rust_catalogue, unicode_name_contract
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS

FIXTURES=Path(__file__).parent/'fixtures'


@pytest.fixture
def native_tools():
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    osmium=os.environ.get('RIVERFAHRPLAN_TEST_OSMIUM_COMMAND') or shutil.which('osmium')
    if not worker or not osmium: pytest.skip('optional Rust worker and osmium required')
    assert Path(worker).is_file()
    return str(Path(worker).resolve()),str(Path(osmium).resolve())


def make_pbf(data,path,osmium):
    root=ET.Element('osm',version='0.6')
    for record in sorted(data['elements'],key=lambda e:({'node':0,'way':1,'relation':2}[e['type']],int(e['id']))):
        attrs={'id':str(record['id']),'version':'1'}
        if record['type']=='node': attrs.update(lon=str(record['lon']),lat=str(record['lat']))
        element=ET.SubElement(root,record['type'],attrs)
        for node in record.get('nodes',[]): ET.SubElement(element,'nd',ref=str(node))
        for member in record.get('members',[]):
            if member.get('ref') is not None:
                ET.SubElement(element,'member',type=member['type'],ref=str(member['ref']),role=member.get('role') or '')
        for key,value in record.get('tags',{}).items(): ET.SubElement(element,'tag',k=key,v=value)
    xml=path.with_suffix('.osm')
    ET.ElementTree(root).write(xml,encoding='utf-8',xml_declaration=True)
    subprocess.run([osmium,'cat',str(xml),'-o',str(path)],check=True,capture_output=True)
    return path


@pytest.mark.parametrize('fixture', ['graph_contract_edges.json', 'muehlengraben_terminal_and_lake.json', 'multiway_side_stream.json', 'rhumekanal_terminal_connections.json', 'simple_river.json'])
def test_native_pbf_matches_python_filter_and_coordinates(fixture,native_tools,tmp_path):
    worker,osmium=native_tools
    source=make_pbf(json.loads((FIXTURES/fixture).read_text()),tmp_path/'input.osm.pbf',osmium)
    dataset=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    path=tmp_path/'output.geojson'
    phases={}
    result=write_pbf_rust_catalogue([source],path,command=worker,osmium_command=osmium,phase_times=phases)
    canonical=lambda v:json.dumps(v,sort_keys=True,allow_nan=False)
    assert canonical(json.loads(path.read_text()))==canonical(build_catalogue(dataset))
    assert result['dataset_counts']=={'nodes':len(dataset.nodes),'ways':len(dataset.ways),'relations':len(dataset.relations)}
    assert 'rust_pbf_import_seconds' in phases
    assert not list(tmp_path.glob('catalogue-pbf-*'))


def test_native_pbf_overlap_uses_argument_order_and_unicode_contract(native_tools,tmp_path):
    worker,osmium=native_tools
    first={'elements':[
        {'type':'node','id':1,'lon':10.5326753,'lat':51.7645905},
        {'type':'node','id':2,'lon':10.533,'lat':51.765},
        {'type':'node','id':3,'lon':10.534,'lat':51.766},
        {'type':'way','id':10,'nodes':[1,2],'tags':{'waterway':'stream','name':'\u001c Straße \u001c','wikidata':'Q1'}},
        {'type':'way','id':11,'nodes':[2,3],'tags':{'waterway':'stream','name':' STRASSE '}},
    ]}
    second=json.loads(json.dumps(first))
    second['elements'][0]['lon']=10.5326754
    second['elements'][3]['tags']={'waterway':'stream','name':'Straße'}
    second['elements'][3]['nodes']=[1,3]
    # U+001C is not legal XML: test the PBF Unicode contract with valid XML spaces instead.
    first['elements'][3]['tags']['name']='\u2000Straße\u2000'
    a=make_pbf(first,tmp_path/'a.osm.pbf',osmium)
    b=make_pbf(second,tmp_path/'b.osm.pbf',osmium)
    for index,paths in enumerate([[a,b],[b,a]]):
        dataset=OsmDataset()
        for source in paths: dataset.merge_dataset(load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS))
        path=tmp_path/f'output{index}.geojson'
        write_pbf_rust_catalogue(paths,path,command=worker,osmium_command=osmium)
        assert json.loads(path.read_text())==build_catalogue(dataset)
    assert (tmp_path/'output0.geojson').read_bytes() != (tmp_path/'output1.geojson').read_bytes()


def test_missing_or_corrupt_pbf_is_not_published(native_tools,tmp_path):
    worker,osmium=native_tools
    source=tmp_path/'broken.osm.pbf';source.write_bytes(b'not a PBF')
    target=tmp_path/'output.geojson'
    with pytest.raises(ValueError,match='Rust-PBF-Katalog'):
        write_pbf_rust_catalogue([source],target,command=worker,osmium_command=osmium)
    assert not target.exists()
    assert not list(tmp_path.glob('catalogue-pbf-*'))


def test_unicode_contract_covers_expansion_sigma_and_python_whitespace():
    folds,spaces=unicode_name_contract()
    assert folds['ß']=='ss' and folds['ς']=='σ'
    assert '\u001c' in spaces
    assert ''.join(folds.get(c,c) for c in 'Straße Σς')=='Straße Σς'.casefold()


def test_pbf_benchmark_runs_independent_imports_and_checks_object_counts(native_tools,tmp_path):
    worker,osmium=native_tools
    spec=importlib.util.spec_from_file_location('pbf_benchmark',Path(__file__).parents[1]/'scripts/benchmark-catalogue-pbf.py')
    benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)
    source=make_pbf(json.loads((FIXTURES/'simple_river.json').read_text()),tmp_path/'input.osm.pbf',osmium)
    report=tmp_path/'report.json'
    assert benchmark.main(['--pbf-input',str(source),'--rust-command',worker,'--osmium-command',osmium,
        '--runs','1','--output',str(report)])==0
    output=json.loads(report.read_text())
    assert output['status']=='complete' and output['options']['includes_input_load'] is True
    assert output['runs'][0]['canonical_sha256']==output['runs'][1]['canonical_sha256']
    assert output['runs'][0]['dataset_counts']==output['runs'][1]['dataset_counts']


def test_native_timeout_kills_osmium_descendants_and_cleans_output(tmp_path):
    import sys
    if os.name != 'posix' or not Path('/proc').is_dir(): pytest.skip('POSIX/Linux process cleanup')
    worker=tmp_path/'worker'
    pidfile=tmp_path/'child.pid'
    worker.write_text('#!'+sys.executable+'\n'+
        'import sys,subprocess\nfrom pathlib import Path\nsys.stdin.read()\n'+
        'child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(20)"])\n'+
        f'Path({str(pidfile)!r}).write_text(str(child.pid))\nchild.wait()\n')
    worker.chmod(0o700)
    source=tmp_path/'input.osm.pbf';source.write_bytes(b'fixture')
    path=tmp_path/'output.geojson'
    with pytest.raises(ValueError,match='Rust-PBF-Katalog'):
        write_pbf_rust_catalogue([source],path,command=worker,timeout=1)
    assert not path.exists() and not list(tmp_path.glob('catalogue-pbf-*'))
    assert pidfile.is_file()
    stat=Path('/proc')/pidfile.read_text()/'stat'
    # A killed orphan can remain a zombie until the container's init reaps it.
    assert not stat.exists() or stat.read_text().split()[2]=='Z'


@pytest.mark.parametrize('change', ['counts','geometry'])
def test_pbf_benchmark_mismatch_does_not_report_success(native_tools,tmp_path,monkeypatch,change):
    worker,osmium=native_tools
    spec=importlib.util.spec_from_file_location('pbf_benchmark_failure',Path(__file__).parents[1]/'scripts/benchmark-catalogue-pbf.py')
    benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)
    source=make_pbf(json.loads((FIXTURES/'simple_river.json').read_text()),tmp_path/'input.osm.pbf',osmium)
    original=benchmark.write_pbf_rust_catalogue
    def changed(*args,**kwargs):
        result=original(*args,**kwargs)
        if change=='counts': result['dataset_counts']['nodes']+=1
        else:
            path=Path(args[1]);output=json.loads(path.read_text())
            output['features'][0]['properties']['name']='changed'
            path.write_text(json.dumps(output))
        return result
    monkeypatch.setattr(benchmark,'write_pbf_rust_catalogue',changed)
    report=tmp_path/'report.json'
    assert benchmark.main(['--pbf-input',str(source),'--rust-command',worker,'--osmium-command',osmium,
        '--runs','1','--output',str(report)])==1
    output=json.loads(report.read_text())
    assert output['status']=='failed' and 'median_seconds' not in output
    assert 'output or imported object counts differ' in output['error']


def test_pbf_benchmark_existing_report_is_preserved(tmp_path):
    spec=importlib.util.spec_from_file_location('pbf_benchmark_existing',Path(__file__).parents[1]/'scripts/benchmark-catalogue-pbf.py')
    benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)
    report=tmp_path/'report.json';report.write_text('previous report')
    with pytest.raises(SystemExit):
        benchmark.main(['--pbf-input','unused.pbf','--rust-command','unused', '--output',str(report)])
    assert report.read_text()=='previous report'
