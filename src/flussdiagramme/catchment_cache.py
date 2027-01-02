"""Reuse a completed Catchment-DE import under the regional build lock."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


NATIVE = '.native-noop-state.json'
RECEIPT = '.native-catchments.json'


def native_stamp(root):
    """Rust atomically replaces the receipt after verifying or writing the site."""
    try:
        info = (root / NATIVE).lstat()
        return info.st_dev, info.st_ino, info.st_mtime_ns
    except FileNotFoundError:
        return None
    except OSError:
        return False


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        return None
    value = json.loads(path.read_bytes())
    return value if isinstance(value, dict) else None


def inputs(root, cache, previous):
    # A failed native receipt write is nonfatal. Never trust a stale receipt.
    if previous is False or native_stamp(root) == previous:
        return None
    try:
        native = _read(root / NATIVE)
        if not native or native.get('schema') != 4 or not re.fullmatch(
                r'[0-9a-f]{64}', str(native.get('outputs'))):
            return None
        from . import catchment_de
        from .catchment_batch import _file_hash, _implementation_hash
        import pyproj
        import shapely

        archive = catchment_de.archive_path(cache)
        ogr = shutil.which('ogr2ogr')
        if not ogr or not archive.is_file() or archive.resolve().is_relative_to((root / 'site').resolve()):
            return None
        return dict(site=native['outputs'], archive=_file_hash(archive),
                    source=catchment_de.source_for(archive), importer=_implementation_hash(),
                    reader=_file_hash(Path(__file__).with_name('detail_io.py')),
                    ogr=_file_hash(ogr), shapely=shapely.__version__, geos=shapely.geos_version_string,
                    pyproj=pyproj.__version__, proj=pyproj.proj_version_str)
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def _outputs(root):
    from .catchment_batch import _file_hash
    site = root / 'site'
    files = [site / ('catchments-' + name) for name in
             ('audit.csv', 'official.csv', 'report.json', 'state.json')]
    # Regions without matches may have neither an index nor polygons.
    index = site / 'catchments-index.json'
    polygons = site / 'catchments'
    if index.is_symlink() or polygons.is_symlink():
        raise ValueError('Symlink in GKZ-Ausgabe')
    if index.exists():
        files.append(index)
    if polygons.exists():
        files.extend(sorted(polygons.iterdir()))
    digest = sha256()
    for path in files:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Ungültige GKZ-Ausgabe: {path}')
        digest.update(path.relative_to(site).as_posix().encode() + b'\0')
        digest.update(_file_hash(path).encode())
    return digest.hexdigest()


def reusable(root, key):
    if key is None:
        return False
    try:
        receipt = _read(root / RECEIPT)
        return bool(receipt and receipt.get('schema') == 1 and receipt.get('inputs') == key
                    and receipt.get('outputs') == _outputs(root))
    except (OSError, ValueError):
        return False


def save(root, cache, previous, key):
    if key is None or inputs(root, cache, previous) != key:
        return
    try:
        receipt = dict(schema=1, inputs=key, outputs=_outputs(root))
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            path = Path(tmp) / RECEIPT
            path.write_text(json.dumps(receipt), encoding='utf-8')
            path.replace(root / RECEIPT)
    except (OSError, ValueError) as error:
        print(f'Warnung: GKZ-Cache konnte nicht gespeichert werden: {error}', file=sys.stderr)
