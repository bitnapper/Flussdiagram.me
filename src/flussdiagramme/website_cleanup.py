"""Plan removal of obsolete generator-owned files during a website-only refresh."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import zlib

import ijson


STATE = '.native-website-refresh.jsonl.gz'
PAGE = re.compile(r'rivers/(Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)\.html')
ASSET = re.compile(r'(?:[\w-]+\.(?:js|css|html|json|svg|png|ico)|sitemap-\d{4,5}\.xml|'
                   r'(?:vendor|fonts|icons|errors)/(?:[\w-]+/)*[\w.-]+)')


def managed(name):
    # The native inventory also contains models, tiles and runtime assets.
    # Only track paths owned by the refresh, never renderer CSS or configuration.
    return (PAGE.fullmatch(name) or
            (ASSET.fullmatch(name) and name not in {
                'manifest.json', 'web-index.json', 'config.js', 'rivers.html', 'statistik.html'
            } and not name.startswith(('catchments', 'diagram-'))))


def digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def fingerprint(native):
    if native.is_symlink():
        raise ValueError('Ungültiger Veröffentlichungszustand')
    if native.is_file():
        info = native.stat()
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]
    return None


def previous(native, stamp):
    # A regional build replaces site/ including its native inventory.
    receipt = native.parent.parent / STATE
    if receipt.is_symlink():
        raise ValueError('Ungültiger Website-Aktualisierungsstand')
    if receipt.is_file():
        with gzip.open(receipt, 'rt', encoding='utf-8') as stream:
            if json.loads(next(stream, '')) == stamp:
                for line in stream:
                    name, checksum = json.loads(line)
                    if managed(name):
                        yield name, checksum
                return
    if stamp is not None:
        with native.open('rb') as stream:
            for item in ijson.items(stream, 'result.files.item'):
                name = item['path']
                if name.startswith('site/') and managed(name[5:]):
                    yield name[5:], item['sha256']


def staged_files(directory):
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                yield from staged_files(entry.path)
            elif entry.is_file(follow_symlinks=False):
                yield Path(entry.path)


def plan(site, stage, count, receipt, obsolete):
    try:
        _plan(site, stage, count, receipt, obsolete)
    except (ijson.JSONError, KeyError, TypeError, AttributeError, EOFError, zlib.error) as exc:
        raise ValueError('Ungültiger Website-Aktualisierungsstand') from exc


def _plan(site, stage, count, receipt, obsolete):
    # Unchanged detail pages are absent from the stage. Keep only their IDs
    # in RAM, and stream both inventories and the removal plan to disk.
    with (site / 'manifest.json').open('rb') as stream:
        ids = {row.get('river_id') or row.get('wikidata_id')
               for row in ijson.items(stream, 'rivers.item')}
    if len(ids) != count:
        raise ValueError('Seitenanzahl stimmt nicht mit dem Manifest überein')
    native = site / '.native-publication-state.json'
    stamp = fingerprint(native)
    with gzip.open(receipt, 'wt', encoding='utf-8', compresslevel=1) as out:
        print(json.dumps(stamp), file=out)
        for path in staged_files(stage):
            name = path.relative_to(stage).as_posix()
            if managed(name):
                print(json.dumps([name, digest(path)]), file=out)
                if page := PAGE.fullmatch(name):
                    ids.discard(page[1])
        for name, checksum in previous(native, stamp):
            page = PAGE.fullmatch(name)
            if page and page[1] in ids:
                print(json.dumps([name, checksum]), file=out)
            elif not (stage / name).exists():
                print(json.dumps([name, checksum]), file=obsolete)


def clean(site, obsolete):
    removed = size = 0
    obsolete.seek(0)
    for line in obsolete:
        name, checksum = json.loads(line)
        path = site / name
        if any((site / parent).is_symlink() for parent in reversed(Path(name).parents)):
            continue
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or digest(path) != checksum:
                continue
            current = path.lstat()
            if not os.path.samestat(info, current) or current.st_ctime_ns != info.st_ctime_ns:
                continue
            path.unlink()
            removed += 1
            size += info.st_size
        except FileNotFoundError:
            continue
    return removed, size
