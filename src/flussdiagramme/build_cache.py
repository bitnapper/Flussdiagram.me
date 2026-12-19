"""Input fingerprints for development benchmarks, without a render cache."""
import hashlib
import json
from pathlib import Path

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def file_digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def generator_digest(stylesheet_path=None):
    root = Path(__file__).parent
    files = (sorted(root.glob('*.py')) + sorted((root / 'styles').rglob('*.css'))
             + sorted((root / 'resources').glob('*.json')))
    return digest({'code': [(str(p.relative_to(root)), file_digest(p)) for p in files],
                   'stylesheet': file_digest(stylesheet_path) if stylesheet_path else None})


