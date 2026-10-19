"""Finished-model scans retain object-index bytes, cache behavior and failures."""
import json
import os
from pathlib import Path

import pytest

from riverfahrplan import web_assets as web, object_index_rust as native
from riverfahrplan.worker_session import RustWorkerSession
from test_catalogue_tiles_rust import worker


@pytest.fixture(autouse=True)
def schema113_publication_control(monkeypatch):
    # These tests exercise the retained schema-113 scanner boundary explicitly.
    from functools import partial
    monkeypatch.setattr(web, 'build_object_index', partial(web.build_object_index, _native_publication=False))


CASES = [None, [], True, 3, 'See 🦖',
    {'node_id': 2, 'way_id': 3, 'relation_id': 4},
    {'extension': 10**400, 'node_ids': [10**400, -10**400, 2]},
    {'object_type': 'relation', 'osm_id': 20, 'nested': [{'object_type': 'way', 'osm_id': 30}]},
    {'node_ids': [True, False, None, 0, -1, 1.0, 2, 2, 9007199254740991, 9007199254740992]},
    {'node_ids': {'nested': {'way_id': 9}}, 'way_ids': '12', 'relation_ids': False},
    {'node_ids': 0, 'way_ids': -0.0, 'relation_ids': None},
    {'node_ids': [{'object_type': 'node', 'osm_id': 42}], 'way_id': '55'},
    {'events': [{'object_type': ['node'], 'osm_id': 33}, {'node_ids': [10, 2, 100]}]},
]


def models(root, values):
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for index, value in enumerate(values):
        path = root / f'{index}.json'
        path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        os.utime(path, ns=(1700000000000000000, 1700000000000000000))
        entries.append({'river_id': f'R{index+1}', 'artifacts': {'river_json': path.name}})
    return entries


def published(root):
    files = {p.name: p.read_bytes() for p in (root / 'object-index').glob('*.json')}
    cache = root.parent / f'.{root.name}-object-index-cache.json'
    if cache.exists(): files['cache'] = cache.read_bytes()
    return files


@pytest.mark.parametrize('value', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('session', [False, True])
def test_native_identity_and_cache_bytes_match_python(value, backend, session, worker, tmp_path):
    command = RustWorkerSession(worker) if session else worker
    try:
        expected = None
        for choice in ['python', backend]:
            root = tmp_path / choice
            entries = models(root, [value])
            web.build_object_index(root, entries, backend=choice, rust_command=command)
            if expected is None: expected = published(root)
            assert published(root) == expected
    finally:
        if session: command.close()


def test_bounded_batches_read_models_without_python_json_or_identity_scan(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': i+1} for i in range(67)])
    entries += [{'river_id': 'R999'}, {'river_id': 'R998', 'artifacts': {'river_json': 'missing.json'}}, {}]
    original = native._run
    counts = []
    def measured(command, mode, request, timeout, *, decoder):
        counts.append(len(request['files']))
        assert set(request) == {'schema_version', 'root', 'files', 'input_limit_bytes'}
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', measured)
    def forbidden(*a, **kw): raise AssertionError('Python identity traversal executed')
    monkeypatch.setattr(web, '_object_identities', forbidden)
    read = Path.read_text
    def reader(path, *a, **kw):
        if path.parent == tmp_path and path.suffix == '.json':
            raise AssertionError('Python read a model')
        return read(path, *a, **kw)
    monkeypatch.setattr(Path, 'read_text', reader)
    with RustWorkerSession(worker) as command:
        web.build_object_index(tmp_path, entries, backend='rust', rust_command=command)
    assert counts == [32, 32, 3]
    assert json.loads((tmp_path / 'object-index/067.json').read_bytes()) == {'node/67': ['R67']}


def test_warm_cache_reuse_rebuild_and_removal_match_reference(worker, monkeypatch, tmp_path):
    for backend in ['python', 'rust']:
        root = tmp_path / backend
        entries = models(root, [{'node_id': 30}])
        web.build_object_index(root, entries, backend=backend, rust_command=worker)
        path = root / 'object-index/030.json'; first = path.stat().st_mtime_ns
        with monkeypatch.context() as patch:
            def forbidden(*a, **kw): raise AssertionError('warm cache was rescanned')
            patch.setattr(native, '_run', forbidden)
            patch.setattr(web, '_object_identities', forbidden)
            web.build_object_index(root, entries, backend=backend, rust_command=worker)
        assert path.stat().st_mtime_ns == first
        entries = models(root, [{'way_id': 31}])
        web.build_object_index(root, entries + entries, backend=backend, rust_command=worker)
        assert json.loads((root / 'object-index/031.json').read_text()) == {'way/31': ['R1']}
        web.build_object_index(root, [], backend=backend, rust_command=worker)
        assert json.loads((root / 'object-index/031.json').read_text()) == {}


@pytest.mark.parametrize('failure', ['schema', 'count', 'shape', 'duplicate', 'order', 'unsafe', 'zero', 'kind', 'type'])
def test_bad_response_preserves_shards_and_cache(failure, worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_ids': [2, 3]}])
    web.build_object_index(tmp_path, entries)
    before = published(tmp_path)
    original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        def corrupt(value):
            if failure == 'schema': value['schema_version'] = True
            elif failure == 'count': value['records'] = []
            elif failure == 'shape': value['records'][0]['extra'] = 1
            else:
                value['records'][0]['keys'] = {
                    'duplicate': ['node/2', 'node/2'], 'order': ['node/3', 'node/2'],
                    'unsafe': ['node/9007199254740992'], 'zero': ['node/0'],
                    'kind': ['water/2'], 'type': [2]}[failure]
            return decoder(value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', broken)
    with pytest.raises(ValueError):
        web.build_object_index(tmp_path, entries, backend='compare', rust_command=worker)
    assert published(tmp_path) == before


@pytest.mark.parametrize('failure', ['schema', 'limit', 'batch', 'length', 'mtime', 'relative', 'outside', 'missing', 'directory'])
def test_native_checks_file_contract_before_any_shards_change(failure, worker, monkeypatch, tmp_path):
    root = tmp_path / 'site'; entries = models(root, [{'way_id': 50}])
    web.build_object_index(root, entries); before = published(root)
    original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        file = request['files'][0]
        if failure == 'schema': request['schema_version'] = 112
        elif failure == 'limit': request['input_limit_bytes'] = 2**64 - 1
        elif failure == 'batch': request['files'] *= 33
        elif failure == 'length': file['bytes'] += 1
        elif failure == 'mtime': file['mtime_ns'] += 1
        elif failure == 'relative': file['path'] = '0.json'
        elif failure == 'outside':
            path = tmp_path / 'outside.json'; path.write_text('{}'); file['path'] = str(path)
        elif failure == 'missing': file['path'] = str(root / 'missing')
        else: file['path'] = str(root)
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', broken)
    with RustWorkerSession(worker) as command:
        with pytest.raises(ValueError): web.build_object_index(root, entries, backend='compare', rust_command=command)
    assert published(root) == before


@pytest.mark.parametrize('content', ['{', '{"node_ids":true}', '{"way_ids":7}', '{"node_id":NaN}', '"\\ud800"'])
def test_invalid_model_inputs_adopt_no_index_files(content, worker, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}])
    web.build_object_index(tmp_path, entries); before = published(tmp_path)
    (tmp_path / '0.json').write_text(content)
    with pytest.raises(ValueError): web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    assert published(tmp_path) == before


def test_compare_bypasses_warm_cache_and_detects_valid_but_wrong_keys(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}])
    web.build_object_index(tmp_path, entries); before = published(tmp_path)
    original = native._run
    def wrong(command, mode, request, timeout, *, decoder):
        def corrupt(value):
            value['records'][0]['keys'] = ['node/3']
            return decoder(value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', wrong)
    with pytest.raises(ValueError, match='identity mismatch'):
        web.build_object_index(tmp_path, entries, backend='compare', rust_command=worker)
    assert published(tmp_path) == before


def test_late_batch_failure_preserves_entire_published_generation(worker, tmp_path):
    entries = models(tmp_path, [{'node_id': i+1} for i in range(65)])
    web.build_object_index(tmp_path, entries)
    before = published(tmp_path)
    (tmp_path / '64.json').write_text('{')
    with RustWorkerSession(worker) as command:
        with pytest.raises(ValueError):
            web.build_object_index(tmp_path, entries, backend='compare', rust_command=command)
    assert published(tmp_path) == before


def test_python_size_guard_precedes_native_call(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_ids': [1, 2, 3]}])
    monkeypatch.setattr(native, 'INPUT_LIMIT', 2)
    def forbidden(*a, **kw): raise AssertionError('oversize input reached worker')
    monkeypatch.setattr(native, '_run', forbidden)
    with pytest.raises(ValueError, match='byte limit'):
        web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    assert published(tmp_path) == {}
