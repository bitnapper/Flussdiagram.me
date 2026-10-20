"""Native JSON spelling with lossless, ordered JSON text transport."""
import json
import math
import os
import hashlib
from pathlib import Path

from .artifact_writes import staged_artifact
from .backend_selection import validate_backend
from .graph_rust import _run


def ordered(value, *, compact=False):
    if value is None:
        return "n" if compact else {"type": "null"}
    if isinstance(value, bool):
        return {"b": value} if compact else {"type": "bool", "value": value}
    if isinstance(value, int):
        return {"i": str(value)} if compact else {"type": "int", "value": str(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("native JSON requires finite numbers")
        return {"f": value} if compact else {"type": "float", "value": value}
    if isinstance(value, str):
        return {"s": value} if compact else {"type": "string", "value": value}
    if isinstance(value, (list, tuple)):
        items = [ordered(item, compact=compact) for item in value]
        return {"a": items} if compact else {"type": "array", "value": items}
    if isinstance(value, dict):
        if any(key is not None and not isinstance(key, (str, int, float)) for key in value):
            raise TypeError("unsupported JSON object key")
        items = [[ordered(key, compact=compact), ordered(item, compact=compact)] for key, item in value.items()]
        return {"o": items} if compact else {"type": "object", "value": items}
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def write_json(value, path, *, backend="python", rust_command=None, newline=False):
    validate_backend(backend, rust_command)
    path = Path(path)
    if backend == "python":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + ("\n" if newline else ""), encoding="utf-8")
        return path
    # Text preserves member order, duplicate converted keys and arbitrary-size
    # integers across the worker's ordinary serde_json::Value envelope.
    request = {"schema_version": 84, "json": json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ), "newline": newline}
    with staged_artifact(path) as staged:
        request["output_path"] = os.fspath(staged)
        def decode(result):
            if (type(result) is not dict or set(result) != {"schema_version", "bytes"}
                    or type(result["schema_version"]) is not int or result["schema_version"] != 1
                    or type(result["bytes"]) is not int or result["bytes"] != staged.stat().st_size):
                raise ValueError("invalid native JSON write response")
        _run(rust_command, "--raw-ordered-json", request, 300, decoder=decode)
        if backend == "compare":
            expected = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + ("\n" if newline else "")).encode("utf-8")
            if staged.read_bytes() != expected:
                raise ValueError("Rust/Python ordered JSON byte mismatch")
    return path


def write_model_json(model, path, *, backend='python', rust_command=None, retained_model_key=None, prepared_metadata=None):
    """Write held native model fields with the current Python publication metadata."""
    validate_backend(backend, rust_command)
    if prepared_metadata is not None and (retained_model_key is None or backend == 'python'):
        raise ValueError('Prepared model JSON requires its retained native model')
    if retained_model_key is None or backend == 'python':
        return write_json(model.as_dict(), path, backend=backend, rust_command=rust_command)
    from .worker_session import RustWorkerSession
    if not isinstance(rust_command, RustWorkerSession):
        raise ValueError('retained model JSON requires a caller-owned worker session')
    path = Path(path)
    metadata = None if prepared_metadata is not None else json.dumps(model.metadata, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    with staged_artifact(path) as staged:
        schema = 126 if prepared_metadata is not None else 97
        request = {'schema_version':schema, 'output_path':os.fspath(staged)}
        if prepared_metadata is not None:
            if (type(prepared_metadata) is not dict or set(prepared_metadata) != {'path','ack'}
                    or type(prepared_metadata['ack']) is not dict
                    or prepared_metadata['ack'].get('output_path') != os.fspath(prepared_metadata['path'])):
                raise ValueError('invalid prepared model metadata handoff')
            request.update(metadata_file=prepared_metadata['ack'], metadata_limit_bytes=rust_command._response_limit)
        else:
            request['metadata_json'] = metadata
        value = rust_command.model_json_file(retained_model_key, model.wikidata_id, request)
        fields = {'schema_version','river_id','output_path','bytes'} | ({'key','sha256'} if schema == 126 else set())
        if (type(value) is not dict or set(value) != fields
                or type(value['schema_version']) is not int or value['schema_version'] != schema
                or value['river_id'] != model.wikidata_id or value['output_path'] != os.fspath(staged)
                or type(value['bytes']) is not int or value['bytes'] <= 0):
            raise ValueError('invalid model JSON file acknowledgement')
        if schema == 126 and (value['key'] != retained_model_key or type(value['sha256']) is not str
                or len(value['sha256']) != 64 or any(c not in '0123456789abcdef' for c in value['sha256'])):
            raise ValueError('invalid prepared model JSON file binding')
        if value['bytes'] > rust_command._response_limit:
            raise ValueError('model JSON file byte limit exceeded')
        try:
            with staged.open('rb') as stream: content = stream.read(value['bytes'] + 1)
        except OSError as error:
            raise ValueError('cannot read staged model JSON file') from error
        if len(content) != value['bytes']: raise ValueError('invalid model JSON file byte count')
        if schema == 126 and hashlib.sha256(content).hexdigest() != value['sha256']:
            raise ValueError('invalid prepared model JSON file hash')
        try: data = json.loads(content)
        except (ValueError, UnicodeDecodeError) as error: raise ValueError('invalid model JSON file') from error
        if type(data) is not dict: raise ValueError('invalid model JSON file object')
        identity = data.get('river_id') if model.wikidata_id.startswith(('R', 'W')) else data.get('wikidata_id')
        if (identity != model.wikidata_id
                or (model.wikidata_id.startswith(('R', 'W')) and data.get('wikidata_id') is not None)):
            raise ValueError('invalid model JSON file identity')
        if backend == 'compare':
            expected = json.dumps(model.as_dict(), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            if content != expected: raise ValueError('Rust/Python retained model JSON byte mismatch')
    return path


def write_area_json(river, path, *, backend='python', rust_command=None):
    """Patch existing river JSON with computed areas, without resending its model."""
    validate_backend(backend, rust_command)
    if backend == 'python':
        return write_json(river, path)
    path = Path(path)
    identity = river.get('river_id') or river.get('wikidata_id')
    limit = getattr(rust_command, '_response_limit', 512*1024*1024)
    areas = {'traversed_areas': river['metadata']['traversed_areas'],
             'junction_areas': [branch['junction_areas'] for branch in river.get('branches', [])]}
    request = {'schema_version': 98, 'river_id': identity, 'input_path': os.fspath(path),
               'input_limit_bytes': limit,
               'areas_json': json.dumps(areas, ensure_ascii=False, allow_nan=False, separators=(',', ':'))}
    with staged_artifact(path) as staged:
        request['output_path'] = os.fspath(staged)
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'river_id', 'output_path', 'bytes'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 98
                    or value['river_id'] != identity or value['output_path'] != os.fspath(staged)
                    or type(value['bytes']) is not int or value['bytes'] <= 0):
                raise ValueError('invalid area JSON file acknowledgement')
            if value['bytes'] > limit:
                raise ValueError('area JSON file byte limit exceeded')
            try:
                with staged.open('rb') as stream: content = stream.read(value['bytes'] + 1)
                if len(content) != value['bytes']: raise ValueError('invalid area JSON file byte count')
                data = json.loads(content)
            except (OSError, ValueError, UnicodeDecodeError) as error:
                raise ValueError('invalid area JSON file') from error
            if (type(data) is not dict or (data.get('river_id') or data.get('wikidata_id')) != identity
                    or (identity.startswith(('R', 'W')) and data.get('wikidata_id') is not None)):
                raise ValueError('invalid area JSON file identity')
            if backend == 'compare':
                expected = json.dumps(river, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                if content != expected: raise ValueError('Rust/Python area JSON byte mismatch')
        _run(rust_command, '--river-area-json', request, 300, decoder=decode)
    return path
