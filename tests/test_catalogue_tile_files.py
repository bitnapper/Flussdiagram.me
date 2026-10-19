"""Bounded file-backed tile inputs retain schema-53 output and failure isolation."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from riverfahrplan import catalogue_tiles, catalogue_tiles_rust as native
from riverfahrplan.worker_session import RustWorkerSession
from test_catalogue_tiles_rust import data, snapshot, worker


def inputs(root, catalogue, manifest):
    root.mkdir(parents=True, exist_ok=True)
    for name, value in [('catalogue.geojson', catalogue), ('manifest.json', manifest)]:
        (root / name).write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')


@pytest.mark.parametrize('value', [{}, {'features': [], 'bbox': None},
    {'features': [{'id': 9007199254740993, 'coordinates': [[-0.0, 1e-6]], 'name': 'See 🦖'}], 'tail': True},
    {'rivers': [None, {}, [], 'a\\b"c', False, 3.0]}, {1: 'integer key'}, [1, 2]])
def test_record_chunks_keep_exact_python_json(value):
    assert ''.join(native._input_chunks(value)) == json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


@pytest.mark.parametrize('case', ['line', 'boundary', 'signed_zero', 'multipart', 'collection',
                                 'polygon', 'island', 'multipolygon', 'empty', 'missing_geometry'])
@pytest.mark.parametrize('session', [False, True])
def test_file_transport_matches_inline_and_python(case, session, worker, tmp_path):
    catalogue, manifest = data(case)
    expected = None
    for backend in ['python', 'inline', 'files']:
        root = tmp_path / backend
        inputs(root, catalogue, manifest)
        command = RustWorkerSession(worker) if session else worker
        try:
            catalogue_tiles.write_web_catalogue(catalogue, manifest, root,
                backend='python' if backend == 'python' else 'rust', rust_command=command,
                input_files=backend == 'files')
        finally:
            if session: command.close()
        result = snapshot(root)
        if expected is None: expected = result
        assert result == expected


@pytest.mark.parametrize('failure', ['missing', 'changed', 'whitespace', 'order', 'symlink', 'limit', 'nonfinite', 'unicode'])
def test_python_rejects_inconsistent_input_before_worker(failure, worker, monkeypatch, tmp_path):
    catalogue, manifest = data('line')
    inputs(tmp_path, catalogue, manifest)
    path = tmp_path / 'catalogue.geojson'
    if failure == 'missing': path.unlink()
    elif failure == 'changed': catalogue['features'][0]['properties']['name'] = 'stale'
    elif failure == 'whitespace': path.write_text(path.read_text() + ' ')
    elif failure == 'order': catalogue = dict(reversed(list(catalogue.items())))
    elif failure == 'symlink':
        target = tmp_path / 'target'; path.rename(target); path.symlink_to(target)
    elif failure == 'limit': monkeypatch.setattr(native, 'INPUT_LIMIT', 10)
    elif failure == 'nonfinite': catalogue['bbox'][0] = float('nan')
    else: catalogue['features'][0]['properties']['name'] = '\ud800'
    before = snapshot(tmp_path)
    def forbidden(*a, **kw): raise AssertionError('worker started for rejected input')
    monkeypatch.setattr(native, '_run', forbidden)
    with pytest.raises((ValueError, UnicodeEncodeError)):
        catalogue_tiles.write_web_catalogue(catalogue, manifest, tmp_path, backend='rust', rust_command=worker, input_files=True)
    assert snapshot(tmp_path) == before
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['hash', 'bytes', 'limit', 'zero', 'schema', 'relative',
                                    'directory', 'symlink', 'missing', 'mutated', 'json', 'unknown'])
def test_native_revalidates_inputs_before_publishing(failure, worker, monkeypatch, tmp_path):
    catalogue, manifest = data('line')
    inputs(tmp_path, catalogue, manifest)
    catalogue_tiles.write_web_catalogue(catalogue, manifest, tmp_path)
    before = snapshot(tmp_path)
    original = native._run
    def broken(command, mode, request, timeout, *, decoder):
        assert 'catalogue' not in request and 'manifest' not in request
        assert len(json.dumps(request).encode()) < 2048
        descriptor = request['catalogue_file']
        path = Path(descriptor['path'])
        if failure == 'hash': descriptor['sha256'] = '0' * 64
        elif failure == 'bytes': descriptor['bytes'] += 1
        elif failure == 'limit': request['input_limit_bytes'] = 2**64 - 1
        elif failure == 'zero': request['input_limit_bytes'] = 0
        elif failure == 'schema': request['schema_version'] = 53
        elif failure == 'relative': descriptor['path'] = 'catalogue.geojson'
        elif failure == 'directory': descriptor['path'] = str(tmp_path)
        elif failure in {'symlink', 'missing'}:
            target = tmp_path / 'target'; target.write_bytes(path.read_bytes())
            if failure == 'symlink':
                link = tmp_path / 'link'; link.symlink_to(target); descriptor['path'] = str(link)
            else: descriptor['path'] = str(tmp_path / 'absent')
        elif failure in {'mutated', 'json'}:
            content = b'{' if failure == 'json' else b' ' * descriptor['bytes']
            # Separate file keeps previously published inputs unchanged.
            other = tmp_path / 'bad-input'; other.write_bytes(content); descriptor['path'] = str(other)
            if failure == 'json':
                descriptor.update(bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
        else: request['unexpected'] = True
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(native, '_run', broken)
    with RustWorkerSession(worker) as command:
        with pytest.raises(ValueError):
            catalogue_tiles.write_web_catalogue(catalogue, manifest, tmp_path, backend='rust', rust_command=command, input_files=True)
    after = snapshot(tmp_path)
    assert all(after[name] == content for name, content in before.items())
    assert not list(tmp_path.glob('.riverfahrplan-*'))


def test_file_compare_and_generation_retention(worker, tmp_path):
    catalogue, manifest = data('island')
    for iteration in range(4):
        current = deepcopy(catalogue) if iteration < 2 else {'bbox': None, 'features': []}
        if iteration == 1: current['features'][0]['properties']['name'] = 'Neu'
        results = []
        for backend in ['python', 'compare']:
            root = tmp_path / backend
            inputs(root, current, manifest)
            catalogue_tiles.write_web_catalogue(current, manifest, root, backend=backend,
                rust_command=worker, input_files=backend == 'compare')
            results.append(snapshot(root))
        assert results[0] == results[1]


def test_large_published_input_does_not_consume_request_frame_budget(worker, tmp_path):
    catalogue, manifest = data('empty')
    catalogue['extension'] = 'x' * (17 * 1024 * 1024)
    inputs(tmp_path, catalogue, manifest)
    # The minimum session request budget is 16 MiB. The same valid catalogue
    # exceeds it inline, but file transport only sends descriptors.
    with RustWorkerSession(worker, cache_limit_bytes=1024) as command:
        with pytest.raises(ValueError, match='request byte limit'):
            catalogue_tiles.write_web_catalogue(catalogue, manifest, tmp_path,
                backend='rust', rust_command=command)
    with RustWorkerSession(worker, cache_limit_bytes=1024) as command:
        path, count = catalogue_tiles.write_web_catalogue(catalogue, manifest, tmp_path,
            backend='rust', rust_command=command, input_files=True)
        assert count == 0 and json.loads(path.read_text())['rivers']
