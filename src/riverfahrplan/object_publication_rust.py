"""Validate a complete native object-index generation before per-file adoption."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .graph_rust import _run
from .object_index_rust import SAFE_ID

LIMIT = 512 * 1024 * 1024


def _keys(keys):
    if type(keys) is not list or any(type(k) is not str or
            not re.fullmatch(r'(node|way|relation)/[1-9][0-9]*', k) or
            int(k.split('/')[1]) > SAFE_ID for k in keys):
        raise ValueError('invalid published object identities')
    if keys != sorted(set(keys)):
        raise ValueError('invalid published object identity ordering')


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')


def publish(destination, records, *, backend, rust_command, reference):
    destination = Path(destination)
    directory = destination / 'object-index'
    root = destination.resolve()
    if not directory.resolve().is_relative_to(root):
        raise ValueError('object-index directory outside output')
    cache_path = destination.parent / f'.{destination.name}-object-index-cache.json'
    expected_names = [f'{n:03}.json' for n in range(256)] + ['history.json', 'cache.json']
    inputs = [{k: (os.fspath(v) if k == 'path' else v) for k, v in record.items()}
              for record in records]
    with tempfile.TemporaryDirectory(prefix='.riverfahrplan-object-', dir=directory) as temporary:
        stage = Path(temporary).resolve()
        request = {'schema_version': 114, 'root': os.fspath(root), 'staging_root': os.fspath(stage),
                   'input_limit_bytes': LIMIT, 'output_limit_bytes': LIMIT, 'records': inputs}
        contents = {}
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'files', 'records', 'scanned'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 114
                    or type(value['records']) is not int or value['records'] != len(records)
                    or type(value['scanned']) is not int or value['scanned'] != sum(r['keys'] is None for r in records)
                    or type(value['files']) is not list or len(value['files']) != 258):
                raise ValueError('invalid object publication acknowledgement')
            result = stage / 'result'
            if result.is_symlink() or not result.is_dir():
                raise ValueError('invalid object publication stage')
            total = 0
            for name, record in zip(expected_names, value['files']):
                if (type(record) is not dict or set(record) != {'path', 'bytes', 'sha256'}
                        or record['path'] != name or type(record['bytes']) is not int
                        or record['bytes'] < 0 or type(record['sha256']) is not str):
                    raise ValueError('invalid object publication file record')
                path = result / name
                total += record['bytes']
                if total > LIMIT or path.is_symlink() or not path.is_file() or path.stat().st_size != record['bytes']:
                    raise ValueError('invalid object publication file bounds')
                with path.open('rb') as stream:
                    content = stream.read(record['bytes'] + 1)
                if len(content) != record['bytes'] or hashlib.sha256(content).hexdigest() != record['sha256']:
                    raise ValueError('invalid object publication file hash/length')
                contents[name] = content
            if {p.name for p in result.iterdir()} != set(expected_names):
                raise ValueError('unexpected object publication files')
            cache = json.loads(contents['cache.json'])
            expected_order = list(dict.fromkeys(r['river_id'] for r in records))
            if type(cache) is not dict or list(cache) != expected_order:
                raise ValueError('invalid object publication cache order')
            # Last record wins in the cache; all records contribute to shards.
            last = {r['river_id']: r for r in records}
            for identity, data in cache.items():
                if type(data) is not dict or list(data) != ['stamp', 'keys']:
                    raise ValueError('invalid object publication cache record')
                _keys(data['keys'])
                record = last[identity]
                if (_json(data['stamp']) != _json(record['stamp']) or
                        record['keys'] is not None and data['keys'] != record['keys']):
                    raise ValueError('invalid object publication cache stamp/keys')
            if contents['cache.json'] != _json(cache):
                raise ValueError('noncanonical object publication cache')
            history = json.loads(contents['history.json'])
            last_positions = {r['river_id']: i for i, r in enumerate(records)}
            superseded = [i for i, r in enumerate(records) if last_positions[r['river_id']] != i]
            if type(history) is not list or len(history) != len(superseded):
                raise ValueError('invalid object publication history')
            old_keys = {}
            for position, row in zip(superseded, history):
                if (type(row) is not dict or set(row) != {'position', 'keys'} or
                        type(row['position']) is not int or row['position'] != position):
                    raise ValueError('invalid object publication history record')
                _keys(row['keys'])
                if records[position]['keys'] is not None and row['keys'] != records[position]['keys']:
                    raise ValueError('invalid cached object publication history keys')
                old_keys[position] = row['keys']
            if contents['history.json'] != _json(history):
                raise ValueError('noncanonical object publication history')
            pairs = {(key, record['river_id']) for i, record in enumerate(records)
                     for key in (old_keys[i] if i in old_keys else cache[record['river_id']]['keys'])}
            for bucket, name in enumerate(expected_names[:256]):
                shard = json.loads(contents[name])
                if type(shard) is not dict or list(shard) != sorted(shard):
                    raise ValueError('invalid object publication shard order')
                if contents[name] != _json(shard) + b'\n':
                    raise ValueError('noncanonical object publication shard')
                for key, identities in shard.items():
                    _keys([key])
                    if (int(key.split('/')[1]) % 256 != bucket or type(identities) is not list
                            or not identities or any(type(i) is not str or i not in last for i in identities)
                            or identities != sorted(set(identities))):
                        raise ValueError('invalid object publication shard identity')
                    for identity in identities:
                        if pairs is not None:
                            try: pairs.remove((key, identity))
                            except KeyError as error: raise ValueError('unexpected object publication reference') from error
            if pairs:
                raise ValueError('missing object publication references')
            return value

        _run(rust_command, '--object-publication', request, 300, decoder=decode)
        adoption = {name: stage / 'result' / name for name in expected_names[:256]}
        if backend == 'compare':
            target = stage / 'reference'
            reference(target)
            for name in [*expected_names[:256], 'cache.json']:
                path = (target / 'object-index' / name if name != 'cache.json' else
                        stage / '.reference-object-index-cache.json')
                reference_content = path.read_bytes()
                if reference_content != contents[name]:
                    raise ValueError('Rust/Python object publication byte mismatch')
                contents[name] = reference_content
                if name != 'cache.json':
                    adoption[name] = path
        for name in expected_names[:256]:
            path = directory / name
            if not path.is_file() or path.read_text(encoding='utf-8') != contents[name].decode('ascii'):
                os.replace(adoption[name], path)
        # The cache lives beside the output root, possibly on another filesystem.
        # Copy validated native bytes to a private sibling before atomic adoption.
        temporary_cache = None
        try:
            with tempfile.NamedTemporaryFile(prefix='.riverfahrplan-object-cache-', dir=cache_path.parent, delete=False) as stream:
                temporary_cache = Path(stream.name)
                stream.write(contents['cache.json'])
            os.replace(temporary_cache, cache_path)
        finally:
            if temporary_cache is not None:
                temporary_cache.unlink(missing_ok=True)
