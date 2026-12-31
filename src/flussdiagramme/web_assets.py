"""Prepare the static web client with content-derived asset versions."""
from .backend_selection import validate_backend
import argparse
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from xml.sax.saxutils import escape as xml_escape
from .build_options import DEFAULT_RUST_COMMAND, DEFAULT_SITE_URL
from .resources import default_web_dir
VERSIONED_ASSETS = ('favicon.svg', 'vendor/leaflet.css', 'app.css', 'vendor/leaflet.js', 'metadata.js', 'osm-map-link.js', 'osm-editor.js', 'river-ids.js', 'catchments.js', 'app.js')
SITEMAP_INDEX_MAX_ENTRIES = 50000
SITEMAP_MAX_URLS = 50000
SITEMAP_MAX_BYTES = 52428800
FONT_ASSETS = ('fonts/B612-Regular.ttf', 'fonts/B612-Bold.ttf', 'fonts/LibertinusSerif-Regular.otf', 'fonts/LibertinusSerif-Semibold.otf', 'fonts/LibertinusSerif-Bold.otf')

def content_version(content):
    """Return a compact deterministic version for an asset's exact bytes."""
    return sha256(content).hexdigest()[:12]

def _replace_css_url(css, asset, version):
    pattern = re.compile(f"""url\\((?P<quote>['\\"]?){re.escape(asset)}(?:\\?v=[^)'\\"]+)?(?P=quote)\\)""")
    replacement = f'url(\\g<quote>{asset}?v={version}\\g<quote>)'
    updated, count = pattern.subn(replacement, css)
    if count != 1:
        raise ValueError(f'Expected one CSS reference to {asset}, found {count}')
    return updated

def _replace_html_asset(html, asset, version, required=False):
    pattern = re.compile(f'(?P<prefix>(?:href|src)=")({re.escape(asset)})(?:\\?v=[^"]+)?(?P<suffix>")')
    replacement = f'\\g<prefix>{asset}?v={version}\\g<suffix>'
    updated, count = pattern.subn(replacement, html)
    if required and count != 1:
        raise ValueError(f'Expected one HTML reference to {asset}, found {count}')
    return updated

def _read_tree(source, prefix=''):
    files = {}
    for item in source.iterdir():
        relative_path = f'{prefix}/{item.name}' if prefix else item.name
        if item.is_dir():
            files.update(_read_tree(item, relative_path))
        else:
            files[relative_path] = item.read_bytes()
    return files
OSM_DATA_MARKERS = ('<!-- OSM_DATA_START -->', '<!-- OSM_DATA_END -->')
BUILD_TIME_MARKERS = ('<!-- BUILD_TIME_START -->', '<!-- BUILD_TIME_END -->')

def _legal_section(html, markers):
    before, start, remaining = html.partition(markers[0])
    content, end, after = remaining.partition(markers[1])
    return (before, content.strip(), after) if start and end else None

def read_legal_metadata(path):
    if not path.is_file():
        return {}
    html = path.read_text(encoding='utf-8')
    return {markers: section[1] for markers in (OSM_DATA_MARKERS, BUILD_TIME_MARKERS) if (section := _legal_section(html, markers)) is not None}

def copy_web_assets(source, destination, *, legal_metadata=None, installed_site=None):
    """Copy the web client and add SHA-256 versions to local asset URLs.

    Filenames remain stable so existing deployment scripts and server rules keep
    working. The query value changes automatically whenever the served bytes do.
    Deployment-specific ``config.js`` and generated river artefacts deliberately
    retain stable URLs and must be revalidated by the web server.
    Callers refreshing an existing site can supply its published legal metadata.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    files = _read_tree(source)
    # A pure asset refresh must keep the native build's renderer configuration.
    installed = installed_site or destination
    app = installed / 'app.js'
    if app.is_file() and not app.is_symlink() and any(installed.glob('diagram-*.wasm')):
        with app.open('rb') as previous:
            line = previous.readline()
        prefix = b'window.FLUSSDIAGRAMME_RENDERER = '
        if line.startswith(prefix):
            config = json.loads(line[len(prefix):].rstrip(b';\r\n'))
            config['worker'] = 'diagram-worker.js?v=' + content_version(files['diagram-worker.js'])
            files['app.js'] = prefix + json.dumps(config, separators=(',', ':')).encode() + b';\n' + files['app.js']
    if 'impressum.html' in files:
        html = files['impressum.html'].decode('utf-8')
        for markers, content in (legal_metadata or {}).items():
            section = _legal_section(html, markers)
            if section is not None:
                before, _, after = section
                start, end = markers
                html = f'{before}{start}\n{content}\n{end}{after}'
        files['impressum.html'] = html.encode('utf-8')
    versions = {asset: content_version(files[asset]) for asset in FONT_ASSETS}
    css = files['app.css'].decode('utf-8')
    for asset in FONT_ASSETS:
        css = _replace_css_url(css, asset, versions[asset])
    files['app.css'] = css.encode('utf-8')
    versions.update({asset: content_version(files[asset]) for asset in VERSIONED_ASSETS})
    for relative_path in sorted(files):
        if not relative_path.endswith('.html'):
            continue
        html = files[relative_path].decode('utf-8')
        for asset in VERSIONED_ASSETS:
            html = _replace_html_asset(html, asset, versions[asset], required=relative_path == 'index.html')
        files[relative_path] = html.encode('utf-8')
    for relative_path, content in files.items():
        target = destination / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return versions

def _site_url(value):
    """Validate and normalise the public root URL used in canonical metadata."""
    parts = urlsplit(value)
    if parts.scheme not in {'http', 'https'} or not parts.netloc:
        raise ValueError('Site URL must be an absolute HTTP(S) URL')
    if parts.query or parts.fragment:
        raise ValueError('Site URL must not contain a query or fragment')
    path = parts.path.rstrip('/') + '/'
    return urlunsplit((parts.scheme, parts.netloc, path, '', ''))

def _river_page_path(entry, destination):
    river_id = entry.get('river_id') or entry.get('wikidata_id')
    if not isinstance(river_id, str) or not re.fullmatch('(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)', river_id):
        raise ValueError(f'Invalid river ID in manifest: {river_id!r}')
    return Path(destination) / 'rivers' / f'{river_id}.html'

def _write_sitemaps(destination, urls, site_url, *, backend='rust', rust_command=None):
    validate_backend(backend, rust_command)
    from .sitemap_rust import publish
    return publish(destination, urls, site_url, backend=backend, rust_command=rust_command, max_urls=SITEMAP_MAX_URLS, max_bytes=SITEMAP_MAX_BYTES, max_parts=SITEMAP_INDEX_MAX_ENTRIES)

def build_seo_files(destination, versions, site_url=DEFAULT_SITE_URL, *, sitemap_backend='rust', html_backend='rust', rust_command=None, model_root=None):
    """Create crawlable pages and discovery files from an existing manifest."""
    destination = Path(destination)
    manifest_path = destination / 'manifest.json'
    if not manifest_path.is_file():
        raise ValueError(f'Manifest not found: {manifest_path}')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    rivers = manifest.get('rivers')
    if not isinstance(rivers, list):
        raise ValueError(f'Manifest has no river list: {manifest_path}')
    site_url = _site_url(site_url)
    entries = _seo_entries(rivers)
    sitemap_urls = _write_seo_html(destination, entries, versions, site_url, **{'backend': html_backend, 'rust_command': rust_command, 'model_root': model_root})
    _write_sitemaps(destination, sitemap_urls, site_url, **{'backend': sitemap_backend, 'rust_command': rust_command})
    return len(entries)

def _seo_entries(rivers):
    # Match the viewer's last-entry-wins lookup for shared page URLs.
    pages = {item.get('river_id') or item.get('wikidata_id'): item for item in rivers}
    return sorted(pages.values(), key=lambda item: (str(item.get('name', '')).casefold(), item.get('river_id') or item.get('wikidata_id') or ''))

def _write_seo_html(destination, entries, versions, site_url, *, backend='rust', rust_command=None, model_root=None):
    validate_backend(backend, rust_command)
    from .seo_html_rust import publish
    return publish(destination, entries, versions, site_url, backend=backend, rust_command=rust_command, model_root=model_root)

def _robots_text(site_url):
    return f"User-agent: *\nAllow: /\nSitemap: {urljoin(site_url, 'sitemap.xml')}\n\nUser-Agent: __usage_ai-training\nDisallow: /\n\nUser-Agent: GPTBot\nUser-Agent: ClaudeBot\nDisallow: /\n"

def _write_robots(destination, site_url):
    (destination / 'robots.txt').write_text(_robots_text(site_url), encoding='utf-8')

def build_object_index(destination, entries, *, backend='rust', rust_command=None):
    """Shard object-to-diagram links; reuse unchanged per-river identity lists."""
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    destination = Path(destination)
    directory = destination / 'object-index'
    directory.mkdir(exist_ok=True)
    cache_path = destination.parent / f'.{destination.name}-object-index-cache.json'
    try:
        previous = json.loads(cache_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        previous = {}
    records = []
    pending = []
    for entry in entries:
        river_id = entry.get('river_id') or entry.get('wikidata_id')
        relative = entry.get('artifacts', {}).get('river_json')
        if not river_id or not relative:
            continue
        path = (destination / relative).resolve()
        if not path.is_relative_to(destination.resolve()):
            raise ValueError(f'River artifact outside output: {relative}')
        if not path.is_file():
            continue
        stat = path.stat()
        stamp = [relative, stat.st_mtime_ns, stat.st_size]
        old = previous.get(river_id, {})
        keys = old.get('keys') if old.get('stamp') == stamp else None
        record = {'river_id': river_id, 'stamp': stamp, 'path': path, 'keys': keys}
        if keys is None:
            pending.append(record)
        records.append(record)
    from .object_publication_rust import publish
    return publish(destination, records, backend=backend, rust_command=rust_command)

def prepare_web_site(source, destination, site_url=DEFAULT_SITE_URL, *, object_index_backend='rust', sitemap_backend='rust', html_backend='rust', rust_command=None, legal_metadata=None):
    """Stage assets and generate every manifest-derived discovery page."""
    destination = Path(destination)
    index = destination / 'web-index.json'
    catalogue = destination / 'catalogue.geojson'
    manifest = destination / 'manifest.json'
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding='utf-8'))
        migrated = False
        for entry in data.get('rivers', []):
            artifacts = entry.get('artifacts', {})
            old_path = artifacts.get('embedded_svg')
            if not old_path:
                continue
            legacy = destination / old_path
            web_svg = destination / artifacts['svg']
            if legacy.is_file():
                legacy.replace(web_svg)
            elif web_svg.is_file():
                with web_svg.open('rb') as source_svg:
                    if b'data-embedded="true"' not in source_svg.read(1024 * 1024):
                        raise ValueError(f'Altes Web-SVG fehlt: {legacy}')
            else:
                raise ValueError(f'Altes Web-SVG fehlt: {legacy}')
            del artifacts['embedded_svg']
            migrated = True
        if migrated:
            temporary = manifest.with_suffix('.json.tmp')
            temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
            temporary.replace(manifest)
    if catalogue.is_file() and manifest.is_file() and (not index.is_file() or index.stat().st_mtime_ns < max(catalogue.stat().st_mtime_ns, manifest.stat().st_mtime_ns)):
        from .catalogue_tiles import write_web_catalogue
        write_web_catalogue(json.loads(catalogue.read_text(encoding='utf-8')), data, destination, rust_command=rust_command)
    if manifest.is_file():
        build_object_index(destination, data.get('rivers', []), **{'backend': object_index_backend, 'rust_command': rust_command})
    versions = copy_web_assets(source, destination, legal_metadata=legal_metadata)
    river_count = build_seo_files(destination, versions, site_url, sitemap_backend=sitemap_backend, html_backend=html_backend, rust_command=rust_command)
    return (versions, river_count)

def make_parser():
    parser = argparse.ArgumentParser(description='Copy and content-version the static flussdiagramme web client')
    parser.add_argument('output', type=Path, help='deployable output directory')
    parser.add_argument('--site-url', default=DEFAULT_SITE_URL, help='öffentliche Basis-URL für Canonicals und Sitemap')
    parser.add_argument('--waterbody-diagrams', action='store_true', help='Kreisdiagramme stehender Gewässer aus vorhandenen Build-Artefakten erzeugen (ohne PBF)')
    parser.add_argument('--rust-command', default=os.environ.get('BUILD_RUST_COMMAND') or DEFAULT_RUST_COMMAND, help='Rust-Worker für --waterbody-diagrams')
    return parser

def main(argv=None):
    args = make_parser().parse_args(argv)
    try:
        if args.waterbody_diagrams:
            from .connected_waterbodies import refresh_waterbody_diagrams
            from .worker_session import RustWorkerSession
            print('Gewässerdiagramme: vorhandene Build-Artefakte aufbereiten …', flush=True)
            with RustWorkerSession(args.rust_command) as worker:
                diagrams = refresh_waterbody_diagrams(args.output, backend='rust', rust_command=worker)
            print(f'Gewässerdiagramme: {diagrams} SVGs erzeugt; Webkatalog aktualisieren …', flush=True)
        legal_metadata = read_legal_metadata(args.output / 'impressum.html')
        _versions, count = prepare_web_site(default_web_dir(), args.output, args.site_url, legal_metadata=legal_metadata, rust_command=args.rust_command)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'Fehler: {exc}')
        return 1
    print(f"Weboberfläche vorbereitet: {args.output / 'index.html'} ({count} Gewässerseiten)")
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
