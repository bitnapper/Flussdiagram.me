"""Native tile clipping/serialization with validated index-last publication."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from .backend_selection import validate_backend
from .graph_rust import _run
from .passage_polygons import geos_runtime


INPUT_LIMIT = 512 * 1024 * 1024


def _input_chunks(value):
    """Use the C encoder per top-level record, avoiding per-coordinate hashing."""
    def encode(part):
        return json.dumps(part, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if type(value) is not dict or any(type(key) is not str for key in value):
        yield encode(value)
        return
    yield '{'
    for position, (key, part) in enumerate(value.items()):
        if position: yield ','
        yield encode(key)
        yield ':'
        if type(part) is list:
            yield '['
            for index, record in enumerate(part):
                if index: yield ','
                yield encode(record)
            yield ']'
        else:
            yield encode(part)
    yield '}'


def _input_file(path, expected):
    """Bind an already published compact JSON file to the caller's exact value."""
    digest = hashlib.sha256()
    size = 0
    for part in _input_chunks(expected):
        content = part.encode('utf-8')
        size += len(content)
        if size + 1 > INPUT_LIMIT:
            raise ValueError('native tile input byte limit exceeded')
        digest.update(content)
    digest.update(b'\n')
    size += 1
    path = path.absolute()
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError('native tile input file mismatch')
    actual = hashlib.sha256()
    with path.open('rb') as stream:
        remaining = size
        while remaining:
            content = stream.read(min(1024 * 1024, remaining))
            if not content:
                raise ValueError('native tile input file truncated')
            actual.update(content)
            remaining -= len(content)
        if stream.read(1):
            raise ValueError('native tile input file grew')
    if actual.digest() != digest.digest():
        raise ValueError('native tile input content mismatch')
    return {'path': os.fspath(path), 'bytes': size, 'sha256': digest.hexdigest()}


def write(catalogue, manifest, output_dir, *, backend, rust_command, reference, input_files=False):
    validate_backend(backend, rust_command)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    library, version = geos_runtime()
    with tempfile.TemporaryDirectory(prefix='.riverfahrplan-tiles-', dir=output_dir) as directory:
        staged = Path(directory)
        request = {'schema_version': 53, 'catalogue': catalogue, 'manifest': manifest,
                   'geos_library': library, 'geos_version': version, 'output_dir': os.fspath(staged)}
        if input_files:
            request = {'schema_version': 112,
                       'catalogue_file': _input_file(output_dir / 'catalogue.geojson', catalogue),
                       'manifest_file': _input_file(output_dir / 'manifest.json', manifest),
                       'geos_library': library, 'geos_version': version,
                       'output_dir': os.fspath(staged), 'input_limit_bytes': INPUT_LIMIT}
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'index', 'files'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 1
                    or type(value['index']) is not dict or type(value['files']) is not list):
                raise ValueError('invalid native tile response')
            index = value['index']
            if (set(index) != {'schema_version', 'bbox', 'tile_size', 'tiles', 'rivers'}
                    or type(index['schema_version']) is not int or index['schema_version'] != 1
                    or index['bbox'] != catalogue.get('bbox') or index['tile_size'] != .25
                    or type(index['tiles']) is not list or type(index['rivers']) is not list
                    or len(index['rivers']) != len(manifest['rivers'])
                    or len(index['tiles']) != len(value['files'])):
                raise ValueError('invalid native web index')
            if json.loads((staged / 'web-index.json').read_text()) != index:
                raise ValueError('native web index file mismatch')
            keys = []
            names = []
            valid_ids = {f['id'] for f in catalogue['features']}
            for tile, record in zip(index['tiles'], value['files']):
                if (type(tile) is not list or len(tile) != 3 or any(type(n) is not int for n in tile[:2])
                        or type(tile[2]) is not str or not re.fullmatch(r'-?\d+_-?\d+-[a-f0-9]{12}\.geojson', tile[2])
                        or type(record) is not dict or set(record) != {'filename', 'sha256'}
                        or record['filename'] != tile[2] or type(record['sha256']) is not str):
                    raise ValueError('invalid native tile identity')
                content = (staged / 'catalogue-tiles' / tile[2]).read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                if digest != record['sha256'] or tile[2] != f'{tile[0]}_{tile[1]}-{digest[:12]}.geojson':
                    raise ValueError('invalid native tile content hash')
                data = json.loads(content)
                if (type(data) is not dict or set(data) != {'type', 'features'}
                        or data['type'] != 'FeatureCollection' or not isinstance(data['features'], list)
                        or not data['features'] or any(f.get('id') not in valid_ids for f in data['features'])):
                    raise ValueError('invalid native tile features')
                keys.append(tuple(tile[:2])); names.append(tile[2])
            if keys != sorted(set(keys)):
                raise ValueError('invalid native tile ordering')
            return index, names
        index, names = _run(rust_command, '--web-catalogue', request, 300, decoder=decode)
        if backend == 'compare':
            with tempfile.TemporaryDirectory(prefix='.riverfahrplan-reference-', dir=output_dir) as reference_dir:
                reference_path, _ = reference(Path(reference_dir))
                if reference_path.read_bytes() != (staged / 'web-index.json').read_bytes():
                    raise ValueError('Rust/Python web index byte mismatch')
                expected_tiles = Path(reference_dir) / 'catalogue-tiles'
                if sorted(p.name for p in expected_tiles.glob('*.geojson')) != sorted(names):
                    raise ValueError('Rust/Python tile identity mismatch')
                for name in names:
                    if (expected_tiles / name).read_bytes() != (staged / 'catalogue-tiles' / name).read_bytes():
                        raise ValueError('Rust/Python tile byte mismatch')
        index_path = output_dir / 'web-index.json'
        previous = set()
        if index_path.is_file():
            old = json.loads(index_path.read_text(encoding='utf-8'))
            previous = {row[2] for row in old.get('tiles', []) if len(row) == 3 and Path(row[2]).name == row[2]}
        tile_dir = output_dir / 'catalogue-tiles'
        tile_dir.mkdir(parents=True, exist_ok=True)
        for name in names:
            target = tile_dir / name
            if not target.is_file():
                os.replace(staged / 'catalogue-tiles' / name, target)
        os.replace(staged / 'web-index.json', index_path)
        for path in tile_dir.glob('*.geojson'):
            if path.name not in set(names) | previous:
                path.unlink()
        return index_path, len(names)
