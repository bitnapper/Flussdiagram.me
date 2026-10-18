"""Compact views, hash-bound updates and streaming file validation."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan import area_file_rust as adapter
from riverfahrplan.areas import AreaIndex
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data


def model(identity='Q1'):
    return {'wikidata_id': identity if identity.startswith('Q') else None,
            **({'river_id': identity} if identity.startswith(('R', 'W')) else {}),
            'main_path': [1, 2, 3], 'name': 'Straße 🦖',
            'metadata': {'keep': [2**200, -0.0, 1e-5, 5e-324]},
            'branches': [{'junction_lon': 0.0, 'junction_lat': 0.0, 'label': 'x'},
                         {'junction_lon': None, 'junction_lat': 1.0}]}


@pytest.mark.parametrize('identity', ['Q1', 'R2', 'W3'])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
@pytest.mark.parametrize('session_mode', [False, True])
@pytest.mark.parametrize('case', ['way', 'hole', 'sort', 'missing_outer'])
def test_file_view_matches_legacy(identity, backend, session_mode, case, worker, tmp_path, monkeypatch):
    dataset = data(case); index = AreaIndex(dataset, backend='compare', rust_command=worker)
    source = model(identity); path = tmp_path/'river.json'; path.write_text(json.dumps(source, ensure_ascii=False))
    expected = deepcopy(source)
    expected['metadata']['traversed_areas'] = index.intersect(source['main_path'], dataset.nodes)
    for b in expected['branches']: b['junction_areas'] = index.containing_point(b.get('junction_lon'), b.get('junction_lat'))
    if backend == 'rust':
        def forbidden(*a, **kw): raise AssertionError('complete file read into Python')
        monkeypatch.setattr(Path, 'read_text', forbidden); monkeypatch.setattr(Path, 'read_bytes', forbidden)
    with RustWorkerSession(worker) if session_mode else nullcontext(worker) as command:
        before = command.stats() if session_mode else None
        adapter.enrich_area_file(path, identity, index, dataset.nodes, backend=backend, rust_command=command)
        if session_mode: assert command.stats() == before
    with path.open('rb') as stream: actual = stream.read()
    assert actual == json.dumps(expected, ensure_ascii=False, separators=(',', ':')).encode()
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['extra', 'schema', 'bool', 'identity', 'hash', 'path_type', 'node_type', 'node_text',
                                    'point_type', 'point_length', 'point_bool', 'point_nan'])
def test_invalid_view_preserves_file(failure, worker, tmp_path, monkeypatch):
    path = tmp_path/'river.json'; path.write_text(json.dumps(model())); previous = path.read_bytes()
    dataset = data('way'); index = AreaIndex(dataset); run = adapter._run
    def corrupt(command, mode, request, timeout, *, decoder):
        assert mode == '--river-area-view'
        def decode(value):
            if failure == 'extra': value['extra'] = None
            elif failure == 'schema': value['schema_version'] = 98
            elif failure == 'bool': value['schema_version'] = True
            elif failure == 'identity': value['river_id'] = 'Q2'
            elif failure == 'hash': value['input_sha256'] = 'x'*64
            elif failure == 'path_type': value['main_path'] = None
            elif failure == 'node_type': value['main_path'] = [True]
            elif failure == 'node_text': value['main_path'] = ['01']
            elif failure == 'point_type': value['branch_coordinates'] = [None]
            elif failure == 'point_length': value['branch_coordinates'] = [[0.0]]
            elif failure == 'point_bool': value['branch_coordinates'] = [[True, 0.0]]
            elif failure == 'point_nan': value['branch_coordinates'] = [[float('nan'), 0.0]]
            return decoder(value)
        return run(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(adapter, '_run', corrupt)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError): adapter.enrich_area_file(path, 'Q1', index, dataset.nodes, rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['extra', 'schema', 'bool', 'identity', 'path', 'length', 'zero', 'bytes_bool',
                                    'hash', 'content', 'missing', 'compare'])
def test_invalid_update_preserves_file(failure, worker, tmp_path, monkeypatch):
    path = tmp_path/'river.json'; path.write_text(json.dumps(model())); previous = path.read_bytes()
    dataset = data('way'); index = AreaIndex(dataset); run = adapter._run
    def corrupt(command, mode, request, timeout, *, decoder):
        if mode != '--river-area-update': return run(command, mode, request, timeout, decoder=decoder)
        def decode(value):
            staged = Path(request['output_path'])
            if failure == 'extra': value['extra'] = None
            elif failure == 'schema': value['schema_version'] = 99
            elif failure == 'bool': value['schema_version'] = True
            elif failure == 'identity': value['river_id'] = 'Q2'
            elif failure == 'path': value['output_path'] = str(path)
            elif failure == 'length': value['bytes'] += 1
            elif failure == 'zero': value['bytes'] = 0
            elif failure == 'bytes_bool': value['bytes'] = True
            elif failure == 'hash': value['sha256'] = '0'*64
            elif failure == 'missing': staged.unlink()
            else:
                content = staged.read_bytes().replace(b'Stra', b'Xtra'); staged.write_bytes(content)
                if failure == 'compare': value['sha256'] = hashlib.sha256(content).hexdigest()
            return decoder(value)
        return run(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(adapter, '_run', corrupt)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError): adapter.enrich_area_file(path, 'Q1', index, dataset.nodes, backend='compare', rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and not list(tmp_path.glob('.riverfahrplan-*'))


def test_source_change_between_view_and_update_is_rejected(worker, tmp_path):
    path = tmp_path/'river.json'; path.write_text(json.dumps(model())); dataset = data('way')
    class ChangingIndex:
        def intersect(self, ids, nodes): path.write_bytes(b'{"wikidata_id":"Q1","main_path":[]}'); return []
        def containing_point(self, lon, lat): return []
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError, match='changed after view'):
            adapter.enrich_area_file(path, 'Q1', ChangingIndex(), dataset.nodes, rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == b'{"wikidata_id":"Q1","main_path":[]}'
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['schema', 'identity', 'limit', 'node', 'branches', 'branch', 'missing_path', 'extra'])
def test_bad_native_views(worker, tmp_path, failure):
    path = tmp_path/'river.json'; source = model(); request = {'schema_version': 99, 'river_id': 'Q1', 'input_path': str(path), 'input_limit_bytes': 100000}
    if failure == 'schema': request['schema_version'] = 98
    elif failure == 'identity': request['river_id'] = 'Q2'
    elif failure == 'limit': request['input_limit_bytes'] = 2
    elif failure == 'node': source['main_path'] = [1.0]
    elif failure == 'branches': source['branches'] = None
    elif failure == 'branch': source['branches'] = [None]
    elif failure == 'missing_path': source.pop('main_path')
    elif failure == 'extra': request['model'] = source
    path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError): session.run('--river-area-view', request, 300, decoder=lambda v: v)
        assert session.stats() == before


def test_large_node_ids_and_bounded_output(worker, tmp_path):
    path = tmp_path/'river.json'; source = model(); source['main_path'] = [2**1000]; path.write_text(json.dumps(source)); previous = path.read_bytes()
    class Index:
        def intersect(self, ids, nodes): assert ids == [2**1000]; return ['x'*100000]
        def containing_point(self, lon, lat): return []
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        before = session.stats()
        with pytest.raises(ValueError, match='output byte limit'):
            adapter.enrich_area_file(path, 'Q1', Index(), {}, rust_command=session)
        assert session.stats() == before
    assert path.read_bytes() == previous and not list(tmp_path.glob('.riverfahrplan-*'))


def test_streaming_validation_never_allocates_complete_file(worker, tmp_path, monkeypatch):
    path = tmp_path/'river.json'; source = model(); source['metadata']['large'] = 'x'*200000
    path.write_text(json.dumps(source)); dataset = data('way'); index = AreaIndex(dataset)
    original = Path.open; sizes = []
    class Stream:
        def __init__(self, inner): self.inner = inner
        def __enter__(self): self.inner.__enter__(); return self
        def __exit__(self, *args): return self.inner.__exit__(*args)
        def read(self, size=-1):
            sizes.append(size); assert 0 < size <= 65536
            return self.inner.read(size)
        def __getattr__(self, name): return getattr(self.inner, name)
    def bounded(self, *args, **kwargs):
        stream = original(self, *args, **kwargs)
        return Stream(stream) if self.name == 'river.json' else stream
    with RustWorkerSession(worker) as session:
        monkeypatch.setattr(Path, 'open', bounded)
        adapter.enrich_area_file(path, 'Q1', index, dataset.nodes, rust_command=session)
    assert len(sizes) > 3 and all(0 < s <= 65536 for s in sizes)
