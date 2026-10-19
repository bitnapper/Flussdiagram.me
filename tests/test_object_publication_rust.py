"""Complete native shard/cache generations, validation and failure isolation."""
import hashlib
import json
from pathlib import Path

import pytest

from riverfahrplan import web_assets as web, object_publication_rust as native
from riverfahrplan.worker_session import RustWorkerSession
from test_object_index_rust import CASES, models, published, worker


@pytest.mark.parametrize('value', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('session', [False, True])
def test_complete_native_generation_matches_python(value, backend, session, worker, tmp_path):
    command = RustWorkerSession(worker) if session else worker
    try:
        expected = None
        for choice in ['python', backend]:
            root = tmp_path / choice
            entries = models(root, [value])
            web.build_object_index(root, entries, backend=choice, rust_command=command)
            if expected is None: expected = published(root)
            assert published(root) == expected
            assert not list(root.rglob('.riverfahrplan-*'))
    finally:
        if session: command.close()


@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_unicode_paths_cache_order_and_duplicate_identity_union(backend, worker, tmp_path):
    result = []
    for choice in ['python', backend]:
        root = tmp_path / choice
        entries = models(root, [{'node_id': 2}, {'way_id': 258}, {'relation_id': 514}])
        source = root / '0.json'; target = root / 'Ä🦖\x7f.json'; source.rename(target)
        entries[0]['artifacts']['river_json'] = target.name
        entries[0]['river_id'] = 'Gewässer🦖\x7f'
        entries[1]['river_id'] = 'R7'; entries[2]['river_id'] = 'R7'
        for _ in range(2):
            web.build_object_index(root, entries, backend=choice, rust_command=worker)
        result.append(published(root))
        assert list(json.loads(result[-1]['cache'])) == ['Gewässer🦖\x7f', 'R7']
        assert json.loads(result[-1]['002.json']) == {'node/2': ['Gewässer🦖\x7f'], 'relation/514': ['R7'], 'way/258': ['R7']}
    assert result[0] == result[1]


def test_one_job_avoids_python_model_reads_and_reference_writers(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': i+1} for i in range(67)])
    original = native._run
    calls = []
    def measured(command, mode, request, timeout, *, decoder):
        calls.append((mode, len(request['records'])))
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', measured)
    def forbidden(*a, **kw): raise AssertionError('Python model scan or reference publication ran')
    monkeypatch.setattr(web, '_object_identities', forbidden)
    monkeypatch.setattr(web, '_write_object_records', forbidden)
    read = Path.read_text
    def reading(path, *a, **kw):
        if path.parent == tmp_path and path.suffix == '.json': forbidden()
        return read(path, *a, **kw)
    monkeypatch.setattr(Path, 'read_text', reading)
    with RustWorkerSession(worker) as command:
        web.build_object_index(tmp_path, entries, backend='rust', rust_command=command)
    assert calls == [('--object-publication', 67)]
    assert json.loads((tmp_path / 'object-index/067.json').read_bytes()) == {'node/67': ['R67']}


def test_warm_cache_skips_scans_and_keeps_shard_mtimes(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}])
    web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    before = published(tmp_path); path = tmp_path / 'object-index/002.json'; stamp = path.stat().st_mtime_ns
    original = native._run
    def warm(command, mode, request, timeout, *, decoder):
        assert all(r['keys'] is not None for r in request['records'])
        def checked(value):
            assert value['scanned'] == 0
            return decoder(value)
        return original(command, mode, request, timeout, decoder=checked)
    monkeypatch.setattr(native, '_run', warm)
    web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    assert published(tmp_path) == before and path.stat().st_mtime_ns == stamp


def test_changed_missing_and_removed_models_match_reference(worker, tmp_path):
    results = []
    for backend in ['python', 'rust']:
        root = tmp_path / backend; entries = models(root, [{'node_id': 2}, {'way_id': 3}])
        web.build_object_index(root, entries, backend=backend, rust_command=worker)
        entries = models(root, [{'relation_id': 258}, {'node_id': 5}]); (root / '1.json').unlink()
        web.build_object_index(root, entries, backend=backend, rust_command=worker)
        results.append(published(root))
        web.build_object_index(root, [], backend=backend, rust_command=worker)
        assert all(json.loads(v) == {} for v in published(root).values())
    assert results[0] == results[1]


def corrupt_file(request, value, name, data):
    content = json.dumps(data, ensure_ascii=True, separators=(',', ':')).encode('ascii')
    if name not in {'cache.json', 'history.json'}: content += b'\n'
    (Path(request['staging_root']) / 'result' / name).write_bytes(content)
    record = next(r for r in value['files'] if r['path'] == name)
    record.update(bytes=len(content), sha256=hashlib.sha256(content).hexdigest())


@pytest.mark.parametrize('failure', ['schema', 'count', 'scans', 'path', 'hash', 'bytes', 'extra',
    'symlink', 'cache_stamp', 'cache_order', 'cache_fields', 'cache_type', 'missing', 'extra_reference',
    'bucket', 'ids_order', 'history', 'history_position'])
def test_corrupt_generation_preserves_all_public_files_and_cache(failure, worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}, {'way_id': 258}])
    web.build_object_index(tmp_path, entries); before = published(tmp_path)
    original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        def corrupt(value):
            root = Path(request['staging_root']) / 'result'
            if failure == 'schema': value['schema_version'] = True
            elif failure == 'count': value['files'].pop()
            elif failure == 'scans': value['scanned'] += 1
            elif failure == 'path': value['files'][0]['path'] = '../escape'
            elif failure == 'hash': value['files'][0]['sha256'] = '0' * 64
            elif failure == 'bytes': value['files'][0]['bytes'] = True
            elif failure == 'extra': (root / 'extra').write_text('x')
            elif failure == 'symlink':
                path = root / '000.json'; target = root.parent / 'target'; path.rename(target); path.symlink_to(target)
            elif failure.startswith('cache_'):
                data = json.loads((root / 'cache.json').read_bytes())
                if failure == 'cache_stamp': data['R1']['stamp'][1] += 1
                elif failure == 'cache_order': data = dict(reversed(list(data.items())))
                elif failure == 'cache_fields': data['R1'] = dict(reversed(list(data['R1'].items())))
                else: data['R1']['stamp'][1] = True
                corrupt_file(request, value, 'cache.json', data)
            elif failure.startswith('history'):
                corrupt_file(request, value, 'history.json', [{'position': True if failure.endswith('position') else 0, 'keys': []}])
            else:
                data = json.loads((root / '002.json').read_bytes())
                if failure == 'missing': data.pop('node/2')
                elif failure == 'extra_reference': data['relation/514'] = ['R1']; data = dict(sorted(data.items()))
                elif failure == 'bucket': data['node/3'] = data.pop('node/2'); data = dict(sorted(data.items()))
                else: data['node/2'] = ['R2', 'R1']
                corrupt_file(request, value, '002.json', data)
            return decoder(value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', broken)
    with pytest.raises(ValueError): web.build_object_index(tmp_path, entries, backend='compare', rust_command=worker)
    assert published(tmp_path) == before
    assert not list(tmp_path.rglob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['schema', 'limit', 'output_limit', 'root', 'stage', 'nonempty',
    'stamp', 'length', 'path', 'outside', 'cached_order', 'cached_unsafe'])
def test_native_contract_failure_adopts_nothing(failure, worker, monkeypatch, tmp_path):
    root = tmp_path / 'site'; entries = models(root, [{'node_id': 2}])
    web.build_object_index(root, entries); before = published(root)
    original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        record = request['records'][0]
        if failure == 'schema': request['schema_version'] = 113
        elif failure == 'limit': request['input_limit_bytes'] = 0
        elif failure == 'output_limit': request['output_limit_bytes'] = 1
        elif failure == 'root': request['root'] = '.'
        elif failure == 'stage':
            path = tmp_path / 'outside'; path.mkdir(); request['staging_root'] = str(path)
        elif failure == 'nonempty': (Path(request['staging_root']) / 'occupied').write_text('x')
        elif failure == 'stamp': record['stamp'][1] += 1
        elif failure == 'length': record['stamp'][2] += 1
        elif failure == 'path': record['path'] = '0.json'
        elif failure == 'outside': record['path'] = str(tmp_path / 'outside-model.json')
        elif failure == 'cached_order': record['keys'] = ['node/3', 'node/2']
        else: record['keys'] = ['node/9007199254740992']
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', broken)
    with RustWorkerSession(worker) as command:
        with pytest.raises(ValueError): web.build_object_index(root, entries, backend='rust', rust_command=command)
    assert published(root) == before and not list(root.rglob('.riverfahrplan-*'))


def test_late_model_failure_preserves_prior_generation(worker, tmp_path):
    entries = models(tmp_path, [{'node_id': i+1} for i in range(67)])
    web.build_object_index(tmp_path, entries); before = published(tmp_path)
    (tmp_path / '66.json').write_text('{')
    with pytest.raises(ValueError): web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    assert published(tmp_path) == before and not list(tmp_path.rglob('.riverfahrplan-*'))


def test_compare_detects_consistently_wrong_cache_and_shards(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}]); web.build_object_index(tmp_path, entries)
    before = published(tmp_path); original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        def corrupt(value):
            root = Path(request['staging_root']) / 'result'
            cache = json.loads((root / 'cache.json').read_bytes()); cache['R1']['keys'] = ['node/3']
            corrupt_file(request, value, 'cache.json', cache)
            corrupt_file(request, value, '002.json', {})
            corrupt_file(request, value, '003.json', {'node/3': ['R1']})
            return decoder(value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', broken)
    with pytest.raises(ValueError, match='byte mismatch'):
        web.build_object_index(tmp_path, entries, backend='compare', rust_command=worker)
    assert published(tmp_path) == before
