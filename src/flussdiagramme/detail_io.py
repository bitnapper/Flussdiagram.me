"""Read legacy and gzip-compressed website artifacts."""
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import zlib


def unique_fields(pairs):
    """Reject duplicate keys in persisted admin state instead of silently dropping data."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Doppelter JSON-Schlüssel')
    return result


def detail_path(path):
    """Select a detail file before the caller checks the resolved path."""
    compressed = path.with_name(path.name + '.gz')
    return compressed if not path.exists() and compressed.is_file() else path


def read_json(path, *, limit=None):
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    try:
        with opener(path, 'rb') as stream:
            if limit is None:
                return json.load(stream)
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f'{path}: JSON exceeds input limit')
            return json.loads(data)
    except (gzip.BadGzipFile, EOFError, zlib.error) as error:
        raise ValueError(f'{path}: invalid gzip data') from error


def write_gzip_json(path, value):
    """Replace the file atomically, leaving hardlinked snapshots intact."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp) / path.name
        with target.open('wb') as output, gzip.GzipFile(
                filename='', fileobj=output, mode='wb', compresslevel=6, mtime=0) as stream:
            with io.TextIOWrapper(stream, encoding='utf-8') as text:
                json.dump(value, text, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
                text.write('\n')
        os.replace(target, path)
