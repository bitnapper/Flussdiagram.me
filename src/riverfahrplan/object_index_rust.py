"""Bounded native identity scans of finished model files; Python owns publication."""
import json
import os
import re

from .graph_rust import _run

INPUT_LIMIT = 512 * 1024 * 1024
BATCH_SIZE = 32
SAFE_ID = 9007199254740991


def read_keys(root, records, *, backend, rust_command, reference):
    keys = []
    for start in range(0, len(records), BATCH_SIZE):
        batch = records[start:start + BATCH_SIZE]
        files = [{'path': os.fspath(record['path']), 'bytes': record['stamp'][2],
                  'mtime_ns': record['stamp'][1]} for record in batch]
        if any(value['bytes'] > INPUT_LIMIT for value in files):
            raise ValueError('object-index input byte limit exceeded')
        request = {'schema_version': 113, 'root': os.fspath(root.resolve()),
                   'input_limit_bytes': INPUT_LIMIT, 'files': files}

        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'records'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 113
                    or type(value['records']) is not list or len(value['records']) != len(batch)):
                raise ValueError('invalid object-index response')
            result = []
            for row in value['records']:
                if type(row) is not dict or set(row) != {'keys'} or type(row['keys']) is not list:
                    raise ValueError('invalid object-index record')
                items = row['keys']
                if any(type(key) is not str or not re.fullmatch(r'(node|way|relation)/[1-9][0-9]*', key)
                       or int(key.split('/')[1]) > SAFE_ID for key in items):
                    raise ValueError('invalid object-index identity')
                if items != sorted(set(items)):
                    raise ValueError('invalid object-index identity ordering')
                result.append(items)
            return result

        result = _run(rust_command, '--object-index', request, 300, decoder=decode)
        if backend == 'compare':
            expected = [sorted(set(reference(json.loads(record['path'].read_text(encoding='utf-8')))))
                        for record in batch]
            if result != expected:
                raise ValueError('Rust/Python object-index identity mismatch')
            result = expected
        keys.extend(result)
    return keys
