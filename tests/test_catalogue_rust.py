import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from riverfahrplan.catalogue import build_catalogue, write_catalogue
from riverfahrplan.catalogue_rust import rust_geometries, write_rust_catalogue, write_raw_rust_catalogue
from riverfahrplan.osm import OsmDataset

FIXTURES = Path(__file__).parent/'fixtures'
CASES = json.loads((FIXTURES/'catalogue_reference.json').read_text())['cases']


@pytest.fixture
def worker():
    command = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not command:
        pytest.skip('optional Rust binary not configured')
    assert Path(command).is_file(), 'configured Rust worker must exist'
    return Path(command).resolve()


def load(filename='simple_river.json'):
    dataset = OsmDataset()
    dataset.merge_json(json.loads((FIXTURES/filename).read_text()))
    return dataset


@pytest.mark.parametrize('case', CASES)
def test_real_worker_matches_full_catalogue_reference(case, worker, tmp_path):
    dataset = load(case['fixture'])
    ids = None if case['diagram_ids'] is None else set(case['diagram_ids'])
    output = []
    for backend in ('python', 'rust', 'compare'):
        path, catalogue = write_catalogue(dataset, tmp_path/f'{backend}.geojson', ids,
            case['region_bbox'], geometry_backend=backend, rust_command=worker)
        assert catalogue == case['catalogue']
        output.append(path.read_bytes())
    assert output[0] == output[1] == output[2]


def test_real_worker_preserves_gap_segments_large_ids_and_signed_zero(worker):
    dataset = OsmDataset()
    dataset.merge_json({'elements': [
        {'type':'node','id':9007199254740993,'lon':-0.0,'lat':2},
        {'type':'node','id':2,'lon':1,'lat':3},
        {'type':'way','id':10,'nodes':[9007199254740993,2,999,2,9007199254740993]},
        {'type':'way','id':11,'nodes':[2,2]},
    ]})
    result = rust_geometries(dataset, {'R1':{'way_ids':{10,11,12}}}, worker, 10)['R1']
    assert result['segments'] == [[[-0.0,2.0],[1.0,3.0]],
                                  [[1.0,3.0],[-0.0,2.0]], [[1.0,3.0],[1.0,3.0]]]
    assert result['missing_node_ids'] == [999]
    assert result['missing_way_ids'] == [12]
    assert json.dumps(result['bbox']).startswith('[-0.0,')


@pytest.mark.parametrize('failure', ['missing', 'timeout', 'exit', 'json', 'version', 'groups', 'nan'])
def test_worker_failures_are_visible_and_python_remains_available(failure, monkeypatch):
    dataset = load()
    expected = build_catalogue(dataset)

    def failed(*args, **kwargs):
        if failure == 'missing': raise FileNotFoundError('missing worker')
        if failure == 'timeout': raise subprocess.TimeoutExpired('worker', 1)
        text = {'json':'not json', 'version':'{"schema_version":2,"groups":[]}',
                'groups':'{"schema_version":1,"groups":[]}'}.get(failure, '{}')
        if failure == 'nan':
            groups = json.loads(kwargs['input'])['groups']
            text = json.dumps({'schema_version':1,'groups':[
                {'id':g['id'],'segments':[[[float('nan'),0],[1,1]]],
                 'missing_way_ids':[],'missing_node_ids':[],'bbox':[0,0,1,1]} for g in groups]})
        return SimpleNamespace(returncode=1 if failure == 'exit' else 0,
                               stdout=text, stderr='worker failed')

    monkeypatch.setattr('riverfahrplan.catalogue_rust.subprocess.run', failed)
    with pytest.raises(ValueError, match='Rust-Katalog'):
        build_catalogue(dataset, geometry_backend='rust', rust_command='worker')
    assert build_catalogue(dataset) == expected


def test_compare_rejects_changed_coordinates_without_overwriting_output(worker, tmp_path, monkeypatch):
    import riverfahrplan.catalogue_rust as rust
    original = rust.rust_geometries
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        first = next(iter(result.values()))
        first['segments'][0][0][0] += 0.000001
        return result
    monkeypatch.setattr(rust, 'rust_geometries', changed)
    path = tmp_path/'catalogue.geojson'
    path.write_text('previous output')
    with pytest.raises(ValueError, match='weicht'):
        write_catalogue(load(), path, geometry_backend='compare', rust_command=worker)
    assert path.read_text() == 'previous output'


@pytest.mark.parametrize('case', CASES)
def test_rust_file_export_matches_reference_without_coordinate_reply(case, worker, tmp_path, monkeypatch):
    import riverfahrplan.catalogue_rust as rust
    original = rust._run
    replies = []
    def captured(*args, **kwargs):
        result = original(*args, **kwargs)
        replies.append(result)
        return result
    monkeypatch.setattr(rust, '_run', captured)
    path = tmp_path/'export.geojson'
    result = write_rust_catalogue(load(case['fixture']), path, case['diagram_ids'],
        case['region_bbox'], command=worker)
    output = json.loads(path.read_text())
    canonical = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
    assert canonical(output) == canonical(case['catalogue'])
    assert result == {'schema_version':2, 'features':len(output['features']),
                       'bytes':path.stat().st_size}
    assert replies == [result]


def test_export_does_not_overwrite_existing_file(worker, tmp_path):
    path = tmp_path/'existing.geojson'
    path.write_text('existing output')
    with pytest.raises(ValueError, match='existiert'):
        write_rust_catalogue(load(), path, command=worker)
    assert path.read_text() == 'existing output'


def test_failed_file_export_never_leaves_a_published_output(tmp_path, monkeypatch):
    import riverfahrplan.catalogue_rust as rust
    path = tmp_path/'export.geojson'
    def partial(request, command, timeout, extra_args):
        Path(extra_args[1]).write_text('partial output')
        return {'schema_version':2,'features':1,'bytes':999999}
    monkeypatch.setattr(rust, '_run', partial)
    with pytest.raises(ValueError, match='Exportbestätigung'):
        write_rust_catalogue(load(), path, command='worker')
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_file_export_region_requires_real_segment_contact(worker, tmp_path):
    dataset = OsmDataset()
    dataset.merge_json({'elements':[
        {'type':'node','id':1,'lon':0,'lat':3},
        {'type':'node','id':2,'lon':3,'lat':0},
        {'type':'way','id':1,'nodes':[1,2],'tags':{'waterway':'river','wikidata':'Q1'}},
    ]})
    for bbox in [[0,0,1,1],[1,1,2,2],[1,1,2,1.5]]:
        path = tmp_path/f'{len(list(tmp_path.iterdir()))}.geojson'
        write_rust_catalogue(dataset, path, region_bbox=bbox, command=worker)
        assert json.loads(path.read_text()) == build_catalogue(dataset, region_bbox=bbox)


@pytest.mark.parametrize('backend', ['python', 'rust'])
def test_export_timings_preserve_file_output(backend, worker, tmp_path):
    from math import isfinite
    from time import perf_counter
    phases = {}
    plain, measured = tmp_path/'plain.geojson', tmp_path/'measured.geojson'
    export = write_catalogue if backend == 'python' else write_rust_catalogue
    kwargs = {'command':worker} if backend == 'rust' else {}
    export(load(), plain, **kwargs)
    started = perf_counter()
    export(load(), measured, phase_times=phases, **kwargs)
    elapsed = perf_counter()-started
    assert plain.read_bytes() == measured.read_bytes()
    if backend == 'rust':
        assert set(phases) == {'grouping_seconds', 'request_preparation_seconds',
            'request_json_seconds', 'worker_call_seconds', 'reply_json_seconds',
            'export_finalize_seconds', 'rust_receive_seconds', 'rust_geometry_seconds',
            'rust_file_seconds'}
        # Worker phases are nested inside the parent call; do not add them twice.
        assert sum(phases[k] for k in ('rust_receive_seconds', 'rust_geometry_seconds',
            'rust_file_seconds')) <= phases['worker_call_seconds']
    else:
        assert set(phases) == {'catalogue_build_seconds', 'file_json_seconds', 'file_write_seconds'}
    assert all(isfinite(v) and 0 <= v <= elapsed for v in phases.values())


@pytest.mark.parametrize('bad', [float('nan'), -1.0, True])
def test_invalid_worker_timings_do_not_publish_export(tmp_path, monkeypatch, bad):
    import riverfahrplan.catalogue_rust as rust
    def reply(request, command, timeout, extra_args, phase_times):
        path = Path(extra_args[1])
        path.write_text('{}')
        assert request['measure_phases'] is True
        return {'schema_version':2, 'features':0, 'bytes':2, 'phase_seconds':{
            'rust_receive_seconds':bad, 'rust_geometry_seconds':0.0, 'rust_file_seconds':0.0}}
    monkeypatch.setattr(rust, '_run', reply)
    path = tmp_path/'export.geojson'
    with pytest.raises(ValueError, match='Phasenzeiten'):
        write_rust_catalogue(load(), path, command='worker', phase_times={})
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('case', CASES)
def test_raw_rust_export_matches_frozen_catalogue(case, worker, tmp_path, monkeypatch):
    # No hidden use of Python grouping or metadata in the raw export adapter.
    def forbidden(*args, **kwargs):
        raise AssertionError('Python grouping must not be used')
    monkeypatch.setattr('riverfahrplan.catalogue._catalogue_groups', forbidden)
    monkeypatch.setattr('riverfahrplan.catalogue._group_properties', forbidden)
    phases = {}
    path = tmp_path/'raw.geojson'
    write_raw_rust_catalogue(load(case['fixture']), path, case['diagram_ids'],
        case['region_bbox'], command=worker, phase_times=phases)
    canonical = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
    assert canonical(json.loads(path.read_text())) == canonical(case['catalogue'])
    assert set(phases) == {'raw_request_file_seconds','worker_call_seconds',
        'export_finalize_seconds','rust_receive_seconds','rust_grouping_seconds',
        'rust_geometry_seconds','rust_file_seconds'}
    assert all(type(v) is float and v >= 0 for v in phases.values())
    assert not list(tmp_path.glob('catalogue-raw-*'))


def test_raw_grouping_preserves_nested_roles_components_and_unicode(worker, tmp_path):
    import random
    randomizer = random.Random(731)
    for index in range(24):
        elements = [{'type':'node','id':i,'lon':float(i),'lat':float(i % 3)} for i in range(1,17)]
        names = ['Straße', ' STRASSE ', 'Σ', 'ς', 'K', 'k', 'Same', 'Other', '', '   ']
        types = ['river','stream','canal','fish_pass','pressurised','weir','dam','']
        for i in range(1,25):
            tags = {'name':randomizer.choice(names), 'waterway':randomizer.choice(types)}
            if i % 6 == 0: tags['wikidata'] = randomizer.choice(['Q1','Q2','R4','W6','not-Q'])
            if i % 7 == 0: tags['natural'] = 'water'
            elements.append({'type':'way','id':i, 'nodes':[randomizer.randrange(1,20) for _ in range(3)],'tags':tags})
        for i in range(1,9):
            tags = {'type':randomizer.choice(['waterway','route']), 'name':f'Relation {i}'}
            if i % 2 == 0: tags['waterway'] = randomizer.choice(types)
            if i % 3 == 0: tags['wikidata'] = randomizer.choice(['Q1','Q2','R4'])
            if i == 8: tags['barrier'] = 'dam'
            members = [{'type':'way','ref':randomizer.randrange(1,29),
                        'role':randomizer.choice(['','main_stream','tributary','side_stream',None])}
                       for _ in range(4)]
            members.append({'type':'relation','ref':randomizer.randrange(1,11),
                            'role':randomizer.choice(['','tributary'])})
            members.append({'type':'node','ref':None})
            elements.append({'type':'relation','id':i,'tags':tags,'members':members})
        dataset = OsmDataset()
        dataset.merge_json({'elements':elements})
        diagrams = None if index % 2 else {'Q1','R4','W6'}
        bbox = None if index % 3 else [2.0,0.0,9.0,1.0]
        path = tmp_path/f'{index}.geojson'
        write_raw_rust_catalogue(dataset, path, diagrams, bbox, command=worker)
        canonical = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
        assert canonical(json.loads(path.read_text())) == canonical(build_catalogue(dataset, diagrams, bbox))


@pytest.mark.parametrize('failure', ['existing','timeout','exit','confirmation'])
def test_raw_export_failure_preserves_outputs_and_cleans_transport(failure, tmp_path, monkeypatch):
    path = tmp_path/'output.geojson'
    if failure == 'existing': path.write_text('existing')
    def run(command, **kwargs):
        if failure == 'timeout': raise subprocess.TimeoutExpired('worker',1)
        Path(command[2]).write_text('partial')
        return SimpleNamespace(returncode=1 if failure == 'exit' else 0,
            stdout='{}',stderr='failed')
    monkeypatch.setattr('riverfahrplan.catalogue_rust.subprocess.run',run)
    with pytest.raises(ValueError, match='Rust-Katalog'):
        write_raw_rust_catalogue(load(),path,command='worker',phase_times={})
    assert list(tmp_path.glob('catalogue-raw-*')) == []
    if failure == 'existing': assert path.read_text() == 'existing'
    else: assert not path.exists()


@pytest.mark.parametrize('valid', [True, False])
def test_json_catalogue_cli_publishes_only_valid_native_output(valid, tmp_path, monkeypatch):
    from riverfahrplan import catalogue, catalogue_cli
    from riverfahrplan.catalogue_contract import CATALOGUE_SCHEMA_VERSION

    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'rivers': [{'wikidata_id': 'QTEST'}]}))
    worker = tmp_path / 'worker'
    worker.touch(mode=0o700)
    output = tmp_path / 'catalogue.geojson'
    output.write_text('previous')
    bbox = [9.9, 49.9, 10.1, 50.1]
    expected = {
        'type': 'FeatureCollection',
        'schema_version': CATALOGUE_SCHEMA_VERSION,
        'features': [{'properties': {'geometry_complete': True if valid else None}}],
    }

    def run(command, *, stdin, timeout, **kwargs):
        assert command[:2] == [str(worker), '--raw-output']
        assert timeout == 17
        request = json.load(stdin)
        assert request['schema_version'] == 3
        assert request['diagram_ids'] == ['QTEST']
        assert request['region_bbox'] == bbox
        assert [relation['id'] for relation in request['relations']] == [900]
        target = Path(command[2])
        target.write_text(json.dumps(expected))
        return SimpleNamespace(returncode=0, stderr='', stdout=json.dumps({
            'schema_version': 2, 'features': 1, 'bytes': target.stat().st_size,
        }))

    def forbid_python(*args, **kwargs):
        pytest.fail('native JSON export called the Python catalogue')

    monkeypatch.setattr(catalogue, 'write_catalogue', forbid_python)
    monkeypatch.setattr('riverfahrplan.catalogue_rust.subprocess.run', run)
    status = catalogue_cli.main([
        '--osm-input', str(FIXTURES / 'simple_river.json'),
        '--manifest', str(manifest), '--region-bbox', ','.join(map(str, bbox)),
        '--rust-command', str(worker), '--rust-timeout', '17',
        '--output', str(output),
    ])
    if valid:
        assert status == 0
        assert json.loads(output.read_text()) == expected
    else:
        assert status == 1
        assert output.read_text() == 'previous'
    assert not list(tmp_path.glob('catalogue-*-*'))


def test_json_catalogue_cli_default_matches_python(worker, tmp_path):
    from riverfahrplan import catalogue_cli

    common = ['--osm-input', str(FIXTURES / 'simple_river.json')]
    reference = tmp_path / 'python.geojson'
    native = tmp_path / 'native.geojson'
    assert catalogue_cli.main([*common, '--output', str(reference), '--backend', 'python']) == 0
    assert catalogue_cli.main([*common, '--output', str(native), '--rust-command', str(worker)]) == 0
    assert json.loads(native.read_bytes()) == json.loads(reference.read_bytes())


def test_json_catalogue_cli_missing_worker_preserves_output(tmp_path, monkeypatch, capsys):
    from riverfahrplan import catalogue_cli, cli

    monkeypatch.setattr(cli, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path))
    output = tmp_path / 'catalogue.geojson'
    output.write_bytes(b'existing')
    common = ['--osm-input', str(FIXTURES / 'simple_river.json'), '--output', str(output)]
    with pytest.raises(SystemExit) as error:
        catalogue_cli.main(common)
    assert error.value.code == 2
    assert '--backend python' in capsys.readouterr().err
    assert output.read_bytes() == b'existing'
    assert catalogue_cli.main([*common, '--backend', 'python']) == 0
    assert json.loads(output.read_bytes())['features']


def test_catalogue_cli_default_preserves_legacy_geometry_options(tmp_path, monkeypatch):
    from riverfahrplan import catalogue, catalogue_cli

    output = tmp_path / 'catalogue.geojson'
    assert catalogue_cli.main(['--output', str(output)]) == 0
    assert json.loads(output.read_bytes())['features'] == []

    def write(dataset, path, *args, **kwargs):
        assert dataset.relations and kwargs['geometry_backend'] == 'compare'
        assert kwargs['rust_command'] == Path('worker')
        return path, {'features': []}

    monkeypatch.setattr(catalogue, 'write_catalogue', write)
    assert catalogue_cli.main([
        '--osm-input', str(FIXTURES / 'simple_river.json'), '--output', str(output),
        '--geometry-backend', 'compare', '--rust-command', 'worker',
    ]) == 0
