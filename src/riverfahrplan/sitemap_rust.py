"""Validate native sitemap files and adopt them only after a complete acknowledgement."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urljoin
from xml.sax.saxutils import escape

from .graph_rust import _run

LIMIT = 512 * 1024 * 1024
HEADER = b'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
FOOTER = b'</urlset>\n'
INDEX_HEADER = b'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'


def _expected(urls, site_url, max_urls, max_bytes, max_parts):
    """Independently bind acknowledgements to ordered URLs without building XML files."""
    hashes = []
    digest = hashlib.sha256(HEADER)
    size, count = len(HEADER) + len(FOOTER), 0
    for url in urls:
        if len(url) >= 2048:
            raise ValueError('Sitemap URL is too long')
        line = f'  <url><loc>{escape(url)}</loc></url>\n'.encode('utf-8')
        if len(HEADER) + len(FOOTER) + len(line) > max_bytes:
            raise ValueError('Sitemap URL exceeds the XML byte limit')
        if count and (count >= max_urls or size + len(line) > max_bytes):
            digest.update(FOOTER); hashes.append((size, digest.hexdigest()))
            digest = hashlib.sha256(HEADER); size, count = len(HEADER) + len(FOOTER), 0
        digest.update(line); size += len(line); count += 1
    digest.update(FOOTER); hashes.append((size, digest.hexdigest()))
    expected = []
    if len(hashes) == 1:
        expected.append(('sitemap.xml', *hashes[0]))
    else:
        if len(hashes) > max_parts:
            raise ValueError('Too many Sitemap files for one index')
        digest = hashlib.sha256(INDEX_HEADER); size = len(INDEX_HEADER)
        for index, data in enumerate(hashes, 1):
            name = f'sitemap-{index:04d}.xml'
            expected.append((name, *data))
            line = f'  <sitemap><loc>{escape(urljoin(site_url, name))}</loc></sitemap>\n'.encode('utf-8')
            digest.update(line); size += len(line)
        footer = b'</sitemapindex>\n'; digest.update(footer); size += len(footer)
        if size > max_bytes:
            raise ValueError('Sitemap index exceeds the XML byte limit')
        expected.append(('sitemap.xml', size, digest.hexdigest()))
    robots = f"User-agent: *\nAllow: /\nSitemap: {urljoin(site_url, 'sitemap.xml')}\n".encode('utf-8')
    expected.append(('robots.txt', len(robots), hashlib.sha256(robots).hexdigest()))
    if sum(row[1] for row in expected) > LIMIT:
        raise ValueError('sitemap output exceeds aggregate limit')
    return expected


def publish(destination, urls, site_url, *, backend, rust_command, max_urls, max_bytes, max_parts, reference):
    from .web_assets import _write_robots
    destination = Path(destination)
    if any(type(v) is not int or v <= 0 or v > limit for v, limit in
           [(max_urls, 50_000), (max_bytes, 52_428_800), (max_parts, 50_000)]):
        raise ValueError('invalid sitemap limits')
    # Materialize once: generators must have identical validation and native inputs.
    urls = list(urls)
    expected = _expected(urls, site_url, max_urls, max_bytes, max_parts)
    root = destination.resolve()
    with tempfile.TemporaryDirectory(prefix='.riverfahrplan-sitemap-', dir=root) as temporary:
        stage = Path(temporary)
        request = dict(schema_version=115, root=os.fspath(root), staging_root=os.fspath(stage),
                       urls=urls, part_url_prefix=urljoin(site_url, 'sitemap-'),
                       sitemap_url=urljoin(site_url, 'sitemap.xml'), max_urls=max_urls,
                       max_bytes=max_bytes, max_parts=max_parts, output_limit_bytes=LIMIT)
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version', 'files', 'urls'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 115
                    or type(value['urls']) is not int or value['urls'] != len(urls)
                    or type(value['files']) is not list or len(value['files']) != len(expected)):
                raise ValueError('invalid sitemap acknowledgement')
            result = stage / 'result'
            if result.is_symlink() or not result.is_dir():
                raise ValueError('invalid sitemap stage')
            for row, (name, size, digest) in zip(value['files'], expected):
                if (type(row) is not dict or set(row) != {'path', 'bytes', 'sha256'}
                        or row['path'] != name or type(row['bytes']) is not int
                        or row['bytes'] != size or row['sha256'] != digest):
                    raise ValueError('invalid sitemap file acknowledgement')
                path = result / name
                if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                    raise ValueError('invalid sitemap file bounds')
                actual = hashlib.sha256(); remaining = size
                with path.open('rb') as stream:
                    while remaining:
                        block = stream.read(min(remaining, 1024 * 1024))
                        if not block:
                            raise ValueError('truncated sitemap file')
                        actual.update(block); remaining -= len(block)
                    if stream.read(1):
                        raise ValueError('oversized sitemap file')
                if actual.hexdigest() != digest:
                    raise ValueError('invalid sitemap file hash')
            if {p.name for p in result.iterdir()} != {row[0] for row in expected}:
                raise ValueError('unexpected sitemap files')
            return value
        _run(rust_command, '--sitemap', request, 300, decoder=decode)
        adoption = stage / 'result'
        if backend == 'compare':
            target = stage / 'reference'; target.mkdir()
            reference(target, urls, site_url)
            _write_robots(target, site_url)
            for name, _, _ in expected:
                if (target / name).read_bytes() != (adoption / name).read_bytes():
                    raise ValueError('Rust/Python sitemap byte mismatch')
            adoption = target
        for name, _, _ in expected:
            os.replace(adoption / name, destination / name)
        generated = {row[0] for row in expected}
        for old in destination.glob('sitemap-*.xml'):
            if re.fullmatch(r'sitemap-[0-9]{4,}\.xml', old.name) and old.name not in generated:
                old.unlink()
