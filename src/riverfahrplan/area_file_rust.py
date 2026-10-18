"""Small file view and hash-bound area publication without Python model decoding."""
import hashlib
import json
import math
import os
from pathlib import Path
from .artifact_writes import staged_artifact
from .backend_selection import validate_backend
from .graph_rust import _run


def _hash(value):
    return type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def _coordinate(value):
    if value is None: return True
    if type(value) not in (int, float): return False
    try: return math.isfinite(value)
    except OverflowError: return False


def enrich_area_file(path, river_id, area_index, nodes, *, backend='rust', rust_command=None):
    validate_backend(backend, rust_command)
    if backend == 'python': raise ValueError('area file view requires a native backend')
    path = Path(path)
    limit = getattr(rust_command, '_response_limit', 512*1024*1024)
    reference = json.loads(path.read_text(encoding='utf-8')) if backend == 'compare' else None
    request = {'schema_version': 99, 'river_id': river_id, 'input_path': os.fspath(path), 'input_limit_bytes': limit}
    def decode_view(value):
        if (type(value) is not dict or set(value) != {'schema_version', 'river_id', 'input_sha256', 'main_path', 'branch_coordinates'}
                or type(value['schema_version']) is not int or value['schema_version'] != 99
                or value['river_id'] != river_id or not _hash(value['input_sha256'])
                or type(value['main_path']) is not list or type(value['branch_coordinates']) is not list):
            raise ValueError('invalid area file view')
        ids = []
        for token in value['main_path']:
            if type(token) is not str: raise ValueError('invalid area file node ID')
            try: identity = int(token)
            except ValueError as error: raise ValueError('invalid area file node ID') from error
            if str(identity) != token: raise ValueError('invalid area file node ID')
            ids.append(identity)
        if any(type(p) is not list or len(p) != 2 or not all(_coordinate(v) for v in p) for p in value['branch_coordinates']):
            raise ValueError('invalid area file branch coordinates')
        return value, ids
    view, ids = _run(rust_command, '--river-area-view', request, 300, decoder=decode_view)
    points = view['branch_coordinates']
    if reference is not None:
        expected_points = [[b.get('junction_lon'), b.get('junction_lat')] for b in reference.get('branches', [])]
        if ids != reference['main_path'] or points != expected_points:
            raise ValueError('Rust/Python area file view mismatch')
    batch = getattr(area_index, 'intersect_and_points', None)
    areas = (batch(ids, nodes, points) if batch is not None else
             {'traversed_areas': area_index.intersect(ids, nodes),
              'junction_areas': [area_index.containing_point(lon, lat) for lon, lat in points]})
    if reference is not None:
        reference.setdefault('metadata', {})['traversed_areas'] = areas['traversed_areas']
        for branch, values in zip(reference.get('branches', []), areas['junction_areas']): branch['junction_areas'] = values
    with staged_artifact(path) as staged:
        update = {**request, 'schema_version': 100, 'input_sha256': view['input_sha256'],
                  'output_path': os.fspath(staged),
                  'areas_json': json.dumps(areas, ensure_ascii=False, allow_nan=False, separators=(',', ':'))}
        def decode_update(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'river_id', 'output_path', 'bytes', 'sha256'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 100
                    or value['river_id'] != river_id or value['output_path'] != os.fspath(staged)
                    or type(value['bytes']) is not int or value['bytes'] <= 0 or not _hash(value['sha256'])):
                raise ValueError('invalid area file update acknowledgement')
            if value['bytes'] > limit: raise ValueError('area file output byte limit exceeded')
            count = 0; digest = hashlib.sha256()
            try:
                with staged.open('rb') as stream:
                    while count <= value['bytes']:
                        chunk = stream.read(min(65536, value['bytes'] - count + 1))
                        if not chunk: break
                        count += len(chunk); digest.update(chunk)
            except OSError as error: raise ValueError('cannot read staged area file') from error
            if count != value['bytes'] or digest.hexdigest() != value['sha256']:
                raise ValueError('invalid area file length or hash')
            if reference is not None:
                expected = json.dumps(reference, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                if staged.read_bytes() != expected: raise ValueError('Rust/Python area file byte mismatch')
        _run(rust_command, '--river-area-update', update, 300, decoder=decode_update)
    return path
