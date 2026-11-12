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


@pytest.mark.parametrize('measure_memory', [False, True])
def test_pbf_benchmark_runs_independent_imports_and_checks_object_counts(native_tools,tmp_path,measure_memory):
    if measure_memory and (os.name!='posix' or not Path('/proc').is_dir()):
        pytest.skip('Linux memory measurement')
    worker,osmium=native_tools
    spec=importlib.util.spec_from_file_location('pbf_benchmark',Path(__file__).parents[1]/'scripts/benchmark-catalogue-pbf.py')
    benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)
    source=make_pbf(json.loads((FIXTURES/'simple_river.json').read_text()),tmp_path/'input.osm.pbf',osmium)
    report=tmp_path/'report.json'
    assert benchmark.main(['--pbf-input',str(source),'--rust-command',worker,'--osmium-command',osmium,
        '--runs','1','--output',str(report),*(['--measure-memory'] if measure_memory else [])])==0
    output=json.loads(report.read_text())
    assert output['status']=='complete' and output['options']['includes_input_load'] is True
    assert output['runs'][0]['canonical_sha256']==output['runs'][1]['canonical_sha256']
    assert output['runs'][0]['dataset_counts']==output['runs'][1]['dataset_counts']
    if measure_memory:
        assert output['memory_method']['fresh_process_per_run'] is True
        assert set(output['median_sampled_peak_tree_rss_bytes'])=={'python','rust'}
        assert all(r['memory']['samples']>0 and r['memory']['sampled_peak_tree_rss_bytes']>0 for r in output['runs'])
    else:
        assert 'memory_method' not in output
        assert all('memory' not in r for r in output['runs'])


def test_native_timeout_kills_osmium_descendants_and_cleans_output(tmp_path):
    import sys
    if os.name != 'posix' or not Path('/proc').is_dir(): pytest.skip('POSIX/Linux process cleanup')
    worker=tmp_path/'worker'
    pidfile=tmp_path/'child.pid'
    child_code='from pathlib import Path; import time; '+f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)'
    worker.write_text('#!'+sys.executable+'\n'+
        'import sys,subprocess\nsys.stdin.read()\n'+
        f'child=subprocess.Popen([sys.executable,"-c",{child_code!r}])\nchild.wait()\n')
    worker.chmod(0o700)
    source=tmp_path/'input.osm.pbf';source.write_bytes(b'fixture')
    path=tmp_path/'output.geojson'
    with pytest.raises(ValueError,match='Rust-PBF-Katalog'):
        write_pbf_rust_catalogue([source],path,command=worker,timeout=1)
    assert not path.exists() and not list(tmp_path.glob('catalogue-pbf-*'))
    assert pidfile.is_file()
    stat=Path('/proc')/pidfile.read_text()/'stat'
    # A killed orphan can remain a zombie until the container's init reaps it.
    try:
        state = stat.read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, 'Z'}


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



@pytest.fixture
def pbf_benchmark():
    spec=importlib.util.spec_from_file_location('pbf_memory_benchmark',Path(__file__).parents[1]/'scripts/benchmark-catalogue-pbf.py')
    benchmark=importlib.util.module_from_spec(spec);spec.loader.exec_module(benchmark)
    return benchmark


def test_memory_snapshot_includes_descendants_but_not_unrelated_processes(pbf_benchmark,tmp_path):
    # Names containing ')' must not shift the stat fields; descendants can be
    # discovered before their parents in the directory listing.
    for pid,parent,pages in [(102,101,5),(999,1,100),(100,1,3),(101,100,7)]:
        folder=tmp_path/str(pid);folder.mkdir()
        (folder/'stat').write_text(f'{pid} (name with ) spaces) S {parent} 0 0')
        (folder/'statm').write_text(f'100 {pages} 0')
    page_size=os.sysconf('SC_PAGE_SIZE')
    assert pbf_benchmark.process_tree_rss(100,tmp_path)=={100:3*page_size,101:7*page_size,102:5*page_size}
    assert pbf_benchmark.process_tree_rss(123,tmp_path)=={}


def test_memory_sampling_measures_concurrent_child_allocation(pbf_benchmark,tmp_path,monkeypatch):
    import sys
    if sys.platform!='linux': pytest.skip('Linux /proc required')
    worker=tmp_path/'memory-worker.py'
    worker.write_text('import json,subprocess,sys\nfrom pathlib import Path\n'+
        'Path(sys.argv[2]).with_suffix(".pid").write_text(Path("/proc/self/stat").read_text().split(" ",1)[0])\n'+
        'root=bytearray(8*1024*1024)\n'+
        'child=subprocess.Popen([sys.executable,"-c","import time; data=bytearray(32*1024*1024); time.sleep(0.4)"])\n'+
        'child.wait()\n'+
        'Path(sys.argv[3]).write_text(json.dumps({"seconds":0.4,"phase_seconds":{},"features":1,"dataset_counts":{}}))\n')
    monkeypatch.setattr(pbf_benchmark,'__file__',str(worker))
    result=pbf_benchmark.run_with_memory({},tmp_path)
    assert result['memory']['sampled_peak_tree_rss_bytes']>=40*1024*1024
    assert result['memory']['samples']>=2


def test_memory_worker_failure_is_reported(pbf_benchmark,tmp_path,monkeypatch):
    import sys
    if sys.platform!='linux': pytest.skip('Linux /proc required')
    worker=tmp_path/'failed-worker.py'
    worker.write_text('import sys\nsys.stderr.write("import failed")\nsys.exit(7)\n')
    monkeypatch.setattr(pbf_benchmark,'__file__',str(worker))
    with pytest.raises(ValueError,match='memory worker failed.*Exit 7.*import failed'):
        pbf_benchmark.run_with_memory({},tmp_path)


def test_memory_benchmark_isolated_workers_preserve_parity(pbf_benchmark,tmp_path):
    import sys
    if sys.platform!='linux': pytest.skip('Linux /proc required')
    # Simulated tool outputs exercise orchestration without a Rust installation.
    # Real PBF decoding remains covered separately by native_tools/CI.
    source=tmp_path/'input.osm.pbf';source.write_bytes(b'fixture')
    xml='<osm version="0.6"><node id="1" lon="10" lat="51"/><node id="2" lon="10.1" lat="51.1"/><way id="10"><nd ref="1"/><nd ref="2"/><tag k="waterway" v="stream"/><tag k="name" v="Test"/></way></osm>'
    dataset=OsmDataset()
    import io
    dataset.merge_xml(io.BytesIO(xml.encode()))
    expected=build_catalogue(dataset)
    osmium=tmp_path/'osmium'
    osmium.write_text('#!'+sys.executable+'\n'+f'print({xml!r})\n')
    osmium.chmod(0o700)
    worker=tmp_path/'rust-worker'
    worker.write_text('#!'+sys.executable+'\nimport json,sys\nfrom pathlib import Path\n'+
        'request=json.load(sys.stdin)\nassert request["schema_version"]==4\n'+
        f'content={json.dumps(expected)!r}\n'+
        'target=Path(sys.argv[2]);target.write_text(content)\n'+
        'print(json.dumps({"schema_version":2,"features":1,"bytes":target.stat().st_size,'+
        '"dataset_counts":{"nodes":2,"ways":1,"relations":0},'+
        '"phase_seconds":{key:0.0 for key in ["rust_receive_seconds","rust_grouping_seconds","rust_geometry_seconds","rust_file_seconds","rust_pbf_import_seconds"]}}))\n')
    worker.chmod(0o700)
    report=tmp_path/'report.json'
    assert pbf_benchmark.main(['--pbf-input',str(source),'--rust-command',str(worker),
        '--osmium-command',str(osmium),'--runs','1','--measure-memory','--output',str(report)])==0
    output=json.loads(report.read_text())
    assert output['status']=='complete' and output['inputs_verified'] is True
    assert output['runs'][0]['canonical_sha256']==output['runs'][1]['canonical_sha256']
    assert output['runs'][0]['dataset_counts']==output['runs'][1]['dataset_counts']
    assert all(value>0 for value in output['median_sampled_peak_tree_rss_bytes'].values())
    assert not list(tmp_path.glob('catalogue-pbf-benchmark-*'))


def test_memory_interruption_stops_nested_rust_children(pbf_benchmark,tmp_path,monkeypatch):
    import sys
    if sys.platform!='linux': pytest.skip('Linux /proc required')
    source=tmp_path/'input.osm.pbf';source.write_bytes(b'fixture')
    pidfile=tmp_path/'child-proc.pid'
    child_code='from pathlib import Path; import time; '+f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)'
    worker=tmp_path/'rust-worker'
    worker.write_text('#!'+sys.executable+'\nimport sys,subprocess\nsys.stdin.read()\n'+
        f'child=subprocess.Popen([sys.executable,"-c",{child_code!r}])\nchild.wait()\n')
    worker.chmod(0o700)
    sample=pbf_benchmark.process_tree_rss
    def interrupted(root_pid):
        if pidfile.exists(): raise KeyboardInterrupt()
        return sample(root_pid)
    monkeypatch.setattr(pbf_benchmark,'process_tree_rss',interrupted)
    request={'backend':'rust','paths':[str(source)],'path':str(tmp_path/'output.geojson'),
        'binary':str(worker),'osmium_command':'unused','rust_timeout':10}
    with pytest.raises(KeyboardInterrupt): pbf_benchmark.run_with_memory(request,tmp_path)
    assert pidfile.is_file()
    stat=Path('/proc')/pidfile.read_text()/'stat'
    try:
        state = stat.read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, 'Z'}
    assert not (tmp_path/'output.geojson').exists()
    assert not list(tmp_path.glob('catalogue-pbf-*'))



@pytest.mark.parametrize('bbox', [None,(9.99,49.99,10.001,50.03),(0,0,1,1)])
def test_native_standalone_cli_matches_python_default_filters(native_tools,tmp_path,bbox,monkeypatch):
    from riverfahrplan import catalogue
    worker,osmium=native_tools
    source=make_pbf(json.loads((FIXTURES/'simple_river.json').read_text()),tmp_path/'input.osm.pbf',osmium)
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'rivers':[{'wikidata_id':'QTEST'}]}))
    region=[] if bbox is None else ['--region-bbox',','.join(map(str,bbox))]
    python=tmp_path/'python.geojson';rust=tmp_path/'rust.geojson'
    common=['--pbf-input',str(source),'--osmium-command',osmium,'--manifest',str(manifest),*region]
    assert catalogue.main([*common,'--backend','python','--output',str(python)])==0
    monkeypatch.setattr(catalogue,'load_pbf_dataset',lambda *a,**k:pytest.fail('second PBF import'))
    rust.write_text('previous')
    assert catalogue.main([*common,'--backend','rust','--rust-command',worker,'--output',str(rust)])==0
    assert json.dumps(json.loads(rust.read_text()),sort_keys=True)==json.dumps(json.loads(python.read_text()),sort_keys=True)
    assert not list(tmp_path.glob('catalogue-cli-*'))


def test_native_catalogue_cli_matches_python_for_mixed_inputs(native_tools, tmp_path):
    from riverfahrplan import catalogue_cli

    worker, osmium = native_tools
    fixture = FIXTURES / 'simple_river.json'
    records = json.loads(fixture.read_text())
    pbf = make_pbf(records, tmp_path / 'input.osm.pbf', osmium)
    records['elements'][0]['lat'] = 49.5
    records['elements'].append({
        'type': 'way', 'id': 700, 'nodes': [1, 5],
        'tags': {'waterway': 'stream', 'name': 'JSON-Bach', 'wikidata': 'Q700'},
    })
    json_input = tmp_path / 'input.json'
    json_input.write_text(json.dumps(records))
    python = tmp_path / 'python.geojson'
    rust = tmp_path / 'rust.geojson'
    # PBF still overrides overlapping JSON objects even when listed first.
    common = ['--pbf-input', str(pbf), '--osm-input', str(json_input),
              '--osmium-command', osmium]
    assert catalogue_cli.main([*common, '--output', str(python)]) == 0
    assert catalogue_cli.main([
        *common, '--backend', 'rust', '--rust-command', worker, '--output', str(rust),
    ]) == 0
    expected = json.loads(python.read_text())
    json_stream = next(feature for feature in expected['features']
                       if feature['id'] == 'waterway-Q700')
    assert json_stream['geometry']['coordinates'] == [[10.0, 50.0], [10.01, 50.005]]
    assert json.loads(rust.read_text()) == expected
