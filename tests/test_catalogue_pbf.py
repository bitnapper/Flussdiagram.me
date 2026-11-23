import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import pytest
from riverfahrplan.catalogue_rust import write_pbf_rust_catalogue, unicode_name_contract
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
FIXTURES = Path(__file__).parent / 'fixtures'

@pytest.fixture
def native_tools():
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    osmium = os.environ.get('RIVERFAHRPLAN_TEST_OSMIUM_COMMAND') or shutil.which('osmium')
    if not worker or not osmium:
        pytest.skip('optional Rust worker and osmium required')
    assert Path(worker).is_file()
    return (str(Path(worker).resolve()), str(Path(osmium).resolve()))

def make_pbf(data, path, osmium):
    root = ET.Element('osm', version='0.6')
    for record in sorted(data['elements'], key=lambda e: ({'node': 0, 'way': 1, 'relation': 2}[e['type']], int(e['id']))):
        attrs = {'id': str(record['id']), 'version': '1'}
        if record['type'] == 'node':
            attrs.update(lon=str(record['lon']), lat=str(record['lat']))
        element = ET.SubElement(root, record['type'], attrs)
        for node in record.get('nodes', []):
            ET.SubElement(element, 'nd', ref=str(node))
        for member in record.get('members', []):
            if member.get('ref') is not None:
                ET.SubElement(element, 'member', type=member['type'], ref=str(member['ref']), role=member.get('role') or '')
        for key, value in record.get('tags', {}).items():
            ET.SubElement(element, 'tag', k=key, v=value)
    xml = path.with_suffix('.osm')
    ET.ElementTree(root).write(xml, encoding='utf-8', xml_declaration=True)
    subprocess.run([osmium, 'cat', str(xml), '-o', str(path)], check=True, capture_output=True)
    return path

def test_missing_or_corrupt_pbf_is_not_published(native_tools, tmp_path):
    worker, osmium = native_tools
    source = tmp_path / 'broken.osm.pbf'
    source.write_bytes(b'not a PBF')
    target = tmp_path / 'output.geojson'
    with pytest.raises(ValueError, match='Rust-PBF-Katalog'):
        write_pbf_rust_catalogue([source], target, command=worker, osmium_command=osmium)
    assert not target.exists()
    assert not list(tmp_path.glob('catalogue-pbf-*'))

def test_unicode_contract_covers_expansion_sigma_and_python_whitespace():
    folds, spaces = unicode_name_contract()
    assert folds['ß'] == 'ss' and folds['ς'] == 'σ'
    assert '\x1c' in spaces
    assert ''.join((folds.get(c, c) for c in 'Straße Σς')) == 'Straße Σς'.casefold()

@pytest.mark.parametrize('measure_memory', [False, True])
def test_pbf_benchmark_runs_independent_imports_and_checks_object_counts(native_tools, tmp_path, measure_memory):
    if measure_memory and (os.name != 'posix' or not Path('/proc').is_dir()):
        pytest.skip('Linux memory measurement')
    worker, osmium = native_tools
    spec = importlib.util.spec_from_file_location('pbf_benchmark', Path(__file__).parents[1] / 'scripts/benchmark-catalogue-pbf.py')
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    source = make_pbf(json.loads((FIXTURES / 'simple_river.json').read_text()), tmp_path / 'input.osm.pbf', osmium)
    report = tmp_path / 'report.json'
    assert benchmark.main(['--pbf-input', str(source), '--rust-command', worker, '--osmium-command', osmium, '--runs', '1', '--output', str(report), *(['--measure-memory'] if measure_memory else [])]) == 0
    output = json.loads(report.read_text())
    assert output['status'] == 'complete' and output['options']['includes_input_load'] is True
    assert output['runs'][0]['canonical_sha256'] == output['runs'][1]['canonical_sha256']
    assert output['runs'][0]['dataset_counts'] == output['runs'][1]['dataset_counts']
    if measure_memory:
        assert output['memory_method']['fresh_process_per_run'] is True
        assert set(output['median_sampled_peak_tree_rss_bytes']) == {'python', 'rust'}
        assert all((r['memory']['samples'] > 0 and r['memory']['sampled_peak_tree_rss_bytes'] > 0 for r in output['runs']))
    else:
        assert 'memory_method' not in output
        assert all(('memory' not in r for r in output['runs']))

def test_native_timeout_kills_osmium_descendants_and_cleans_output(tmp_path):
    import sys
    if os.name != 'posix' or not Path('/proc').is_dir():
        pytest.skip('POSIX/Linux process cleanup')
    worker = tmp_path / 'worker'
    pidfile = tmp_path / 'child.pid'
    child_code = 'from pathlib import Path; import time; ' + f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)'
    worker.write_text('#!' + sys.executable + '\n' + 'import sys,subprocess\nsys.stdin.read()\n' + f'child=subprocess.Popen([sys.executable,"-c",{child_code!r}])\nchild.wait()\n')
    worker.chmod(448)
    source = tmp_path / 'input.osm.pbf'
    source.write_bytes(b'fixture')
    path = tmp_path / 'output.geojson'
    with pytest.raises(ValueError, match='Rust-PBF-Katalog'):
        write_pbf_rust_catalogue([source], path, command=worker, timeout=1)
    assert not path.exists() and (not list(tmp_path.glob('catalogue-pbf-*')))
    assert pidfile.is_file()
    stat = Path('/proc') / pidfile.read_text() / 'stat'
    try:
        state = stat.read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, 'Z'}

@pytest.mark.parametrize('change', ['counts', 'geometry'])
def test_pbf_benchmark_mismatch_does_not_report_success(native_tools, tmp_path, monkeypatch, change):
    worker, osmium = native_tools
    spec = importlib.util.spec_from_file_location('pbf_benchmark_failure', Path(__file__).parents[1] / 'scripts/benchmark-catalogue-pbf.py')
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    source = make_pbf(json.loads((FIXTURES / 'simple_river.json').read_text()), tmp_path / 'input.osm.pbf', osmium)
    original = benchmark.write_pbf_rust_catalogue

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        if change == 'counts':
            result['dataset_counts']['nodes'] += 1
        else:
            path = Path(args[1])
            output = json.loads(path.read_text())
            output['features'][0]['properties']['name'] = 'changed'
            path.write_text(json.dumps(output))
        return result
    monkeypatch.setattr(benchmark, 'write_pbf_rust_catalogue', changed)
    report = tmp_path / 'report.json'
    assert benchmark.main(['--pbf-input', str(source), '--rust-command', worker, '--osmium-command', osmium, '--runs', '1', '--output', str(report)]) == 1
    output = json.loads(report.read_text())
    assert output['status'] == 'failed' and 'median_seconds' not in output
    assert 'output or imported object counts differ' in output['error']

def test_pbf_benchmark_existing_report_is_preserved(tmp_path):
    spec = importlib.util.spec_from_file_location('pbf_benchmark_existing', Path(__file__).parents[1] / 'scripts/benchmark-catalogue-pbf.py')
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    report = tmp_path / 'report.json'
    report.write_text('previous report')
    with pytest.raises(SystemExit):
        benchmark.main(['--pbf-input', 'unused.pbf', '--rust-command', 'unused', '--output', str(report)])
    assert report.read_text() == 'previous report'

@pytest.fixture
def pbf_benchmark():
    spec = importlib.util.spec_from_file_location('pbf_memory_benchmark', Path(__file__).parents[1] / 'scripts/benchmark-catalogue-pbf.py')
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    return benchmark

def test_memory_snapshot_includes_descendants_but_not_unrelated_processes(pbf_benchmark, tmp_path):
    for pid, parent, pages in [(102, 101, 5), (999, 1, 100), (100, 1, 3), (101, 100, 7)]:
        folder = tmp_path / str(pid)
        folder.mkdir()
        (folder / 'stat').write_text(f'{pid} (name with ) spaces) S {parent} 0 0')
        (folder / 'statm').write_text(f'100 {pages} 0')
    page_size = os.sysconf('SC_PAGE_SIZE')
    assert pbf_benchmark.process_tree_rss(100, tmp_path) == {100: 3 * page_size, 101: 7 * page_size, 102: 5 * page_size}
    assert pbf_benchmark.process_tree_rss(123, tmp_path) == {}

def test_memory_sampling_measures_concurrent_child_allocation(pbf_benchmark, tmp_path, monkeypatch):
    import sys
    if sys.platform != 'linux':
        pytest.skip('Linux /proc required')
    worker = tmp_path / 'memory-worker.py'
    worker.write_text('import json,subprocess,sys\nfrom pathlib import Path\n' + 'Path(sys.argv[2]).with_suffix(".pid").write_text(Path("/proc/self/stat").read_text().split(" ",1)[0])\n' + 'root=bytearray(8*1024*1024)\n' + 'child=subprocess.Popen([sys.executable,"-c","import time; data=bytearray(32*1024*1024); time.sleep(0.4)"])\n' + 'child.wait()\n' + 'Path(sys.argv[3]).write_text(json.dumps({"seconds":0.4,"phase_seconds":{},"features":1,"dataset_counts":{}}))\n')
    monkeypatch.setattr(pbf_benchmark, '__file__', str(worker))
    result = pbf_benchmark.run_with_memory({}, tmp_path)
    assert result['memory']['sampled_peak_tree_rss_bytes'] >= 40 * 1024 * 1024
    assert result['memory']['samples'] >= 2

def test_memory_worker_failure_is_reported(pbf_benchmark, tmp_path, monkeypatch):
    import sys
    if sys.platform != 'linux':
        pytest.skip('Linux /proc required')
    worker = tmp_path / 'failed-worker.py'
    worker.write_text('import sys\nsys.stderr.write("import failed")\nsys.exit(7)\n')
    monkeypatch.setattr(pbf_benchmark, '__file__', str(worker))
    with pytest.raises(ValueError, match='memory worker failed.*Exit 7.*import failed'):
        pbf_benchmark.run_with_memory({}, tmp_path)

def test_memory_interruption_stops_nested_rust_children(pbf_benchmark, tmp_path, monkeypatch):
    import sys
    if sys.platform != 'linux':
        pytest.skip('Linux /proc required')
    source = tmp_path / 'input.osm.pbf'
    source.write_bytes(b'fixture')
    pidfile = tmp_path / 'child-proc.pid'
    child_code = 'from pathlib import Path; import time; ' + f'Path({str(pidfile)!r}).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]); time.sleep(20)'
    worker = tmp_path / 'rust-worker'
    worker.write_text('#!' + sys.executable + '\nimport sys,subprocess\nsys.stdin.read()\n' + f'child=subprocess.Popen([sys.executable,"-c",{child_code!r}])\nchild.wait()\n')
    worker.chmod(448)
    sample = pbf_benchmark.process_tree_rss

    def interrupted(root_pid):
        if pidfile.exists():
            raise KeyboardInterrupt()
        return sample(root_pid)
    monkeypatch.setattr(pbf_benchmark, 'process_tree_rss', interrupted)
    request = {'backend': 'rust', 'paths': [str(source)], 'path': str(tmp_path / 'output.geojson'), 'binary': str(worker), 'osmium_command': 'unused', 'rust_timeout': 10}
    with pytest.raises(KeyboardInterrupt):
        pbf_benchmark.run_with_memory(request, tmp_path)
    assert pidfile.is_file()
    stat = Path('/proc') / pidfile.read_text() / 'stat'
    try:
        state = stat.read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        state = None
    assert state in {None, 'Z'}
    assert not (tmp_path / 'output.geojson').exists()
    assert not list(tmp_path.glob('catalogue-pbf-*'))

def test_native_catalogue_cli_matches_python_for_mixed_inputs(native_tools, tmp_path):
    from riverfahrplan import catalogue_cli
    worker, osmium = native_tools
    fixture = FIXTURES / 'simple_river.json'
    records = json.loads(fixture.read_text())
    pbf = make_pbf(records, tmp_path / 'input.osm.pbf', osmium)
    records['elements'][0]['lat'] = 49.5
    records['elements'].append({'type': 'way', 'id': 700, 'nodes': [1, 5], 'tags': {'waterway': 'stream', 'name': 'JSON-Bach', 'wikidata': 'Q700'}})
    json_input = tmp_path / 'input.json'
    json_input.write_text(json.dumps(records))
    python = tmp_path / 'python.geojson'
    rust = tmp_path / 'rust.geojson'
    common = ['--pbf-input', str(pbf), '--osm-input', str(json_input), '--osmium-command', osmium]
    assert catalogue_cli.main([*common, '--backend', 'python', '--output', str(python)]) == 0
    assert catalogue_cli.main([*common, '--rust-command', worker, '--output', str(rust)]) == 0
    expected = json.loads(python.read_text())
    json_stream = next((feature for feature in expected['features'] if feature['id'] == 'waterway-Q700'))
    assert json_stream['geometry']['coordinates'] == [[10.0, 50.0], [10.01, 50.005]]
    assert json.loads(rust.read_text()) == expected
