"""Refresh a native website from its manifest, without loading OSM or models."""
import argparse
from datetime import datetime
from html import escape
import json
import os
from pathlib import Path
import subprocess
import tempfile

from . import website_cleanup
from .build_locks import build_lock
from .build_options import DEFAULT_RUST_COMMAND
from .resources import default_web_dir
from .native_contracts import unicode_name_contract
from .web_assets import (DEFAULT_SITE_URL, OSM_DATA_MARKERS, _site_url,
                         copy_web_assets, read_legal_metadata)

START, END = OSM_DATA_MARKERS


def source_section(paths, osmium):
    rows = []
    for path in paths:
        path = Path(path).resolve(strict=True)
        result = subprocess.run([osmium, 'fileinfo', '-g',
                                 'header.option.osmosis_replication_timestamp', str(path)],
                                capture_output=True, text=True, timeout=30, check=True)
        stamp = result.stdout.strip()
        if stamp:
            parsed = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ')
            if parsed.strftime('%Y-%m-%dT%H:%M:%SZ') != stamp:
                raise ValueError(f'Ungültiges PBF-Exportdatum: {path}')
            value = f'<time datetime="{stamp}">{stamp}</time>'
        else:
            value = 'nicht im PBF-Header angegeben'
        rows.append(f'<li>{escape(path.name)}: {value}</li>')
    return ('<h2>OSM-Datenstand</h2><p>Datenstand der verwendeten PBF-Exporte (UTC), '
            'nicht das Datum der Diagrammerzeugung:</p><ul>' + ''.join(rows) + '</ul>')


def _install_tree(stage, site, *, validate):
    # scandir keeps only the current directory stack, even for millions of pages.
    with os.scandir(stage) as items:
        for item in items:
            target = site / item.name
            if item.is_symlink() or target.is_symlink():
                raise ValueError(f'Unsicheres Website-Ziel: {target}')
            if item.is_dir():
                if validate and target.exists() and not target.is_dir():
                    raise ValueError(f'Ungültiges Website-Verzeichnis: {target}')
                if not validate:
                    target.mkdir(exist_ok=True)
                _install_tree(item.path, target, validate=validate)
            elif not item.is_file() or (validate and target.exists() and not target.is_file()):
                raise ValueError(f'Ungültige Website-Datei: {target}')
            elif not validate:
                os.replace(item.path, target)


def _prepare_pages(stage, versions, site_url, rust_command):
    # Only small configuration data crosses stdin. The worker streams the
    # installed manifest and returns a count instead of one receipt per page.
    from .cli import resolve_rust_command
    command = resolve_rust_command(rust_command)
    request = dict(root=str(stage), site_url=_site_url(site_url), casefold=unicode_name_contract()[0],
                   css_version=versions['app.css'], favicon_version=versions['favicon.svg'])
    result = subprocess.run([command, '--refresh-website'], input=json.dumps(request),
                            text=True, stdout=subprocess.PIPE, check=True)
    response = json.loads(result.stdout)
    if not isinstance(response, dict) or type(response.get('pages')) is not int or response['pages'] < 0:
        raise ValueError('Ungültige Antwort zur Website-Aktualisierung')
    return response['pages']


def refresh(output, paths=(), *, source=None, osmium='osmium', site_url=DEFAULT_SITE_URL,
            rust_command=None):
    output = Path(output)
    if output.is_symlink():
        raise ValueError('Website-Ausgabe darf kein Symlink sein')
    root = output.resolve(strict=True)
    site = root / 'site'
    if not (root / '.native-build.json').is_file() or not (site / 'manifest.json').is_file():
        raise ValueError('Website-Aktualisierung benötigt einen vorhandenen nativen Build mit site/manifest.json')
    if site.is_symlink():
        raise ValueError('Website-Ausgabe darf kein Symlink sein')
    source = source or default_web_dir()
    reserved = {'rivers', 'waterbodies', 'object-index', 'catalogue-tiles', 'catchments',
                'manifest.json', 'catalogue.geojson', 'web-index.json', 'rivers.html', 'statistik.html', 'robots.txt'}
    for item in source.iterdir():
        if (item.name in reserved or item.name.startswith(('sitemap', 'catchments-'))
                or (item.name.startswith('.') and item.name != '.well-known')):
            raise ValueError(f'Webressource kollidiert mit generierten Daten: {item.name}')
    with build_lock(root, exclusive=True):
        legal_metadata = read_legal_metadata(site / 'impressum.html')
        if paths:
            legal_metadata[OSM_DATA_MARKERS] = source_section(paths, osmium)
        elif OSM_DATA_MARKERS not in legal_metadata:
            raise ValueError('Kein gespeicherter Datenstand; ursprüngliche PBF mit --pbf-input angeben')
        with tempfile.TemporaryDirectory(prefix='.website-refresh-', dir=root) as temporary:
            stage = Path(temporary)
            versions = copy_web_assets(source, stage, legal_metadata=legal_metadata, installed_site=site)
            count = _prepare_pages(stage, versions, site_url, rust_command)
            _install_tree(stage, site, validate=True)
            with tempfile.TemporaryDirectory(prefix='.refresh-plan-', dir=root) as work, \
                    tempfile.TemporaryFile(mode='w+', encoding='utf-8', dir=work) as obsolete:
                receipt = Path(work) / website_cleanup.STATE
                website_cleanup.plan(site, stage, count, receipt, obsolete)
                (root / '.native-noop-state.json').unlink(missing_ok=True)
                _install_tree(stage, site, validate=False)
                removed, size = website_cleanup.clean(site, obsolete)
                os.replace(receipt, root / website_cleanup.STATE)
                unit = 'Datei' if removed == 1 else 'Dateien'
                print(f'Website-Bereinigung: {removed} {unit} entfernt, {size} Bytes (logisch).')
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='nativer Buildordner, z. B. dist-dach')
    parser.add_argument('--pbf-input', type=Path, action='append', default=[],
                        help='ursprüngliche PBF dieses Builds; nur ihr Header wird gelesen')
    parser.add_argument('--osmium-command', default='osmium')
    parser.add_argument('--site-url', default=DEFAULT_SITE_URL)
    parser.add_argument('--web-assets', type=Path)
    parser.add_argument('--rust-command', default=os.environ.get('BUILD_RUST_COMMAND') or DEFAULT_RUST_COMMAND,
                        help='Rust-Worker für HTML, Sitemap und robots.txt')
    args = parser.parse_args(argv)
    if not args.rust_command:
        parser.error('--rust-command benötigt einen ausführbaren Rust-Worker')
    try:
        if (os.environ.get('FLUSSDIAGRAMME_BUILD_LOCAL_WORKER') == '1'
                and Path(args.rust_command).resolve() == Path(DEFAULT_RUST_COMMAND).resolve()):
            subprocess.run(['sh', 'scripts/build-worker.sh'], check=True)
        count = refresh(args.output, args.pbf_input, source=args.web_assets,
                        osmium=args.osmium_command, site_url=args.site_url, rust_command=args.rust_command)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'Website-Aktualisierung fehlgeschlagen: {exc}')
        return 1
    print(f'Website aktualisiert: {args.output / "site"}; {count} Gewässerseiten; kein PBF-Import, kein Rendering.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
