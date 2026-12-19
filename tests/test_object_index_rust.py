"""Finished-model scans retain object-index bytes, cache behavior and failures."""
import json
import os
from pathlib import Path
import pytest
from flussdiagramme import web_assets as web, object_index_rust as native
from flussdiagramme.worker_session import RustWorkerSession
from test_catalogue_tiles_rust import worker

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

def test_bounded_batches_read_models_without_python_json_or_identity_scan(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_id': i + 1} for i in range(67)])
    entries += [{'river_id': 'R999'}, {'river_id': 'R998', 'artifacts': {'river_json': 'missing.json'}}, {}]
    original = native._run
    counts = []

    def measured(command, mode, request, timeout, *, decoder):
        counts.append(len(request['files']))
        assert set(request) == {'schema_version', 'root', 'files', 'input_limit_bytes'}
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', measured)

    def forbidden(*a, **kw):
        raise AssertionError('Python identity traversal executed')
    pass
    read = Path.read_text

    def reader(path, *a, **kw):
        if path.parent == tmp_path and path.suffix == '.json':
            raise AssertionError('Python read a model')
        return read(path, *a, **kw)
    monkeypatch.setattr(Path, 'read_text', reader)
    with RustWorkerSession(worker) as command:
        records=[]
        for entry in entries[:67]:
            path=tmp_path/entry['artifacts']['river_json'];stat=path.stat()
            records.append(dict(path=path,stamp=[path.name,stat.st_mtime_ns,stat.st_size]))
        keys=native.read_keys(tmp_path,records,rust_command=command)
    assert counts == [32, 32, 3]
    assert keys[-1]==['node/67']

def test_warm_cache_reuse_rebuild_and_removal_match_reference(worker, monkeypatch, tmp_path):
    for backend in ['rust']:
        root = tmp_path / backend
        entries = models(root, [{'node_id': 30}])
        web.build_object_index(root, entries, backend=backend, rust_command=worker)
        path = root / 'object-index/030.json'
        first = path.stat().st_mtime_ns
        with monkeypatch.context() as patch:

            def forbidden(*a, **kw):
                raise AssertionError('warm cache was rescanned')
            patch.setattr(native, '_run', forbidden)
            pass
            web.build_object_index(root, entries, backend=backend, rust_command=worker)
        assert path.stat().st_mtime_ns == first
        entries = models(root, [{'way_id': 31}])
        web.build_object_index(root, entries + entries, backend=backend, rust_command=worker)
        assert json.loads((root / 'object-index/031.json').read_text()) == {'way/31': ['R1']}
        web.build_object_index(root, [], backend=backend, rust_command=worker)
        assert json.loads((root / 'object-index/031.json').read_text()) == {}

@pytest.mark.parametrize('content', ['{', '{"node_ids":true}', '{"way_ids":7}', '{"node_id":NaN}', '"\\ud800"'])
def test_invalid_model_inputs_adopt_no_index_files(content, worker, tmp_path):
    entries = models(tmp_path, [{'node_id': 2}])
    web.build_object_index(tmp_path, entries); before = published(tmp_path)
    (tmp_path / '0.json').write_text(content)
    with pytest.raises(ValueError): web.build_object_index(tmp_path, entries, backend='rust', rust_command=worker)
    assert published(tmp_path) == before

def test_python_size_guard_precedes_native_call(worker, monkeypatch, tmp_path):
    entries = models(tmp_path, [{'node_ids': [1, 2, 3]}])
    monkeypatch.setattr(native, 'INPUT_LIMIT', 2)

    def forbidden(*a, **kw):
        raise AssertionError('oversize input reached worker')
    monkeypatch.setattr(native, '_run', forbidden)
    with pytest.raises(ValueError, match='byte limit'):
        path=tmp_path/'0.json';stat=path.stat()
        native.read_keys(tmp_path,[dict(path=path,stamp=[path.name,stat.st_mtime_ns,stat.st_size])],rust_command=worker)
    assert published(tmp_path) == {}
