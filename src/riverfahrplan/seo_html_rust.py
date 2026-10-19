"""Prepare Python scalar semantics, validate and adopt native SEO HTML files."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, urljoin

from .graph_rust import _run

LIMIT = 512 * 1024 * 1024
INPUT_LIMIT = 16 * 1024 * 1024
TEMPLATES = ('index.html', 'impressum.html', 'datenschutz.html')


def _template(root, name):
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('invalid SEO HTML template file')
    before = path.stat()
    if before.st_size > INPUT_LIMIT:
        raise ValueError('SEO HTML template exceeds input limit')
    digest = hashlib.sha256(); remaining = before.st_size
    with path.open('rb') as stream:
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block: raise ValueError('truncated SEO HTML template')
            digest.update(block); remaining -= len(block)
        if stream.read(1): raise ValueError('oversized SEO HTML template')
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('SEO HTML template changed while reading')
    return dict(name=name, path=os.fspath(path), bytes=before.st_size,
                mtime_ns=before.st_mtime_ns, sha256=digest.hexdigest())


def _records(entries, root, site_url):
    from .web_assets import _river_page_path
    records = []
    for entry in entries:
        path = _river_page_path(entry, root); qid = path.stem
        length = entry.get('length_km')
        length = f'{length:.2f}' if isinstance(length, (int, float)) and not isinstance(length, bool) else None
        relative = f'rivers/{quote(qid)}.html'
        osm_type = 'relation' if qid.startswith('R') else 'way'
        records.append(dict(river_id=qid, name=str(entry['name']),
            waterbody=entry.get('entity_kind') == 'waterbody', length=length,
            canonical=urljoin(site_url, relative),
            app_url=urljoin(site_url, f'#wikidata={quote(qid)}' if entry.get('wikidata_id') else f'#osm={osm_type}/{qid[1:]}'),
            wikidata_url=f'https://www.wikidata.org/wiki/{quote(qid)}' if entry.get('wikidata_id') else None,
            relative_url=relative))
    return records


def publish(destination, entries, versions, site_url, *, backend, rust_command, reference):
    root = Path(destination).resolve()
    if (root / 'rivers').is_symlink() or ((root / 'rivers').exists() and not (root / 'rivers').is_dir()):
        raise ValueError('invalid SEO HTML river directory')
    records = _records(entries, root, site_url)
    if len(records) > 1_000_000: raise ValueError('SEO HTML record limit exceeded')
    templates = [_template(root, name) for name in TEMPLATES]
    expected = sorted([*TEMPLATES, 'rivers.html', *{r['relative_url'] for r in records}])
    with tempfile.TemporaryDirectory(prefix='.riverfahrplan-seo-', dir=root) as temporary:
        stage = Path(temporary)
        request = dict(schema_version=116, root=os.fspath(root), staging_root=os.fspath(stage),
            input_limit_bytes=INPUT_LIMIT, output_limit_bytes=LIMIT, site_url=site_url,
            index_url=urljoin(site_url, 'rivers.html'), stylesheet=f"../app.css?v={versions['app.css']}",
            favicon=f"../favicon.svg?v={versions['favicon.svg']}", css_version=str(versions['app.css']),
            favicon_version=str(versions['favicon.svg']), templates=templates, records=records)
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'records', 'pages', 'files'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 116
                    or type(value['records']) is not int or value['records'] != len(records)
                    or type(value['pages']) is not int or value['pages'] != len(expected) - 4
                    or type(value['files']) is not list or len(value['files']) != len(expected)):
                raise ValueError('invalid SEO HTML acknowledgement')
            result = stage / 'result'
            if result.is_symlink() or not result.is_dir(): raise ValueError('invalid SEO HTML stage')
            paths = list(result.rglob('*'))
            if (any(p.is_symlink() for p in paths) or
                    {p.relative_to(result).as_posix() for p in paths} != {*expected, 'rivers'}
                    or not (result / 'rivers').is_dir()):
                raise ValueError('unexpected SEO HTML files/directories')
            total = 0
            for row, name in zip(value['files'], expected):
                if (type(row) is not dict or set(row) != {'path', 'bytes', 'sha256'}
                        or row['path'] != name or type(row['bytes']) is not int or row['bytes'] < 0
                        or type(row['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', row['sha256'])):
                    raise ValueError('invalid SEO HTML file acknowledgement')
                total += row['bytes']; path = result / name
                if total > LIMIT or path.is_symlink() or not path.is_file() or path.stat().st_size != row['bytes']:
                    raise ValueError('invalid SEO HTML file bounds')
                digest = hashlib.sha256(); remaining = row['bytes']
                with path.open('rb') as stream:
                    while remaining:
                        block = stream.read(min(remaining, 1024 * 1024))
                        if not block: raise ValueError('truncated SEO HTML output')
                        digest.update(block); remaining -= len(block)
                    if stream.read(1): raise ValueError('oversized SEO HTML output')
                if digest.hexdigest() != row['sha256']: raise ValueError('invalid SEO HTML output hash')
            return value
        _run(rust_command, '--seo-html', request, 300, decoder=decode)
        adoption = stage / 'result'
        if backend == 'compare':
            target = stage / 'reference'; target.mkdir()
            for template in templates:
                with (root / template['name']).open('rb') as stream:
                    content = stream.read(template['bytes'] + 1)
                if len(content) != template['bytes'] or hashlib.sha256(content).hexdigest() != template['sha256']:
                    raise ValueError('SEO HTML reference template changed')
                (target / template['name']).write_bytes(content)
            reference(target, entries, versions, site_url)
            for name in expected:
                with (target / name).open('rb') as python, (adoption / name).open('rb') as native:
                    while True:
                        block = python.read(1024 * 1024)
                        if block != native.read(1024 * 1024): raise ValueError('Rust/Python SEO HTML byte mismatch')
                        if not block: break
            adoption = target
        river_dir = root / 'rivers'
        if river_dir.is_symlink(): raise ValueError('SEO HTML river directory changed')
        river_dir.mkdir(exist_ok=True)
        for name in expected: os.replace(adoption / name, root / name)
        generated = {Path(r['relative_url']).name for r in records}
        for old in river_dir.glob('*.html'):
            if (re.fullmatch(r'(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)\.html', old.name)
                    and old.name not in generated and old.is_file()): old.unlink()
    return [site_url, *(urljoin(site_url, name) for name in ('rivers.html', 'impressum.html', 'datenschutz.html')),
            *(record['canonical'] for record in records)]
