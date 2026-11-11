"""Refresh a native website from its manifest, without loading OSM or models."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
from hashlib import sha256
from html import escape
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .resources import default_web_dir
from .web_assets import DEFAULT_SITE_URL, copy_web_assets, build_seo_files

START, END = '<!-- OSM_DATA_START -->', '<!-- OSM_DATA_END -->'
DEFAULT_RUST_COMMAND = 'rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry'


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


def refresh(output, paths=(), *, source=None, osmium='osmium', site_url=DEFAULT_SITE_URL,
            rust_command=None):
    seo_backend = 'rust' if rust_command else 'python'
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
                'manifest.json', 'catalogue.geojson', 'web-index.json', 'rivers.html', 'robots.txt'}
    for item in source.iterdir():
        if (item.name in reserved or item.name.startswith(('sitemap', 'catchments-'))
                or (item.name.startswith('.') and item.name != '.well-known')):
            raise ValueError(f'Webressource kollidiert mit generierten Daten: {item.name}')
    # Match the native supervisor and output locks, including its stable sibling lock.
    key = sha256(str(root).encode()).hexdigest()
    with ExitStack() as stack:
        for lock_path in (root.parent / f'.native-run-{key}.lock', root / '.native-build.lock'):
            if lock_path.is_symlink():
                raise ValueError('Build-Lock darf kein Symlink sein')
            lock = stack.enter_context(lock_path.open('a+b'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if paths:
            section = source_section(paths, osmium)
        else:
            old = (site / 'impressum.html').read_text(encoding='utf-8')
            if START not in old or END not in old:
                raise ValueError('Kein gespeicherter Datenstand; ursprüngliche PBF mit --pbf-input angeben')
            section = old.split(START, 1)[1].split(END, 1)[0]
        with tempfile.TemporaryDirectory(prefix='.website-refresh-', dir=root) as temporary:
            stage = Path(temporary)
            shutil.copyfile(site / 'manifest.json', stage / 'manifest.json')
            versions = copy_web_assets(source, stage)
            legal = stage / 'impressum.html'
            html = legal.read_text(encoding='utf-8')
            if START in html and END in html:
                before, rest = html.split(START, 1)
                _, after = rest.split(END, 1)
                legal.write_text(before + START + '\n' + section + '\n' + END + after, encoding='utf-8')
            count = build_seo_files(stage, versions, site_url, html_backend=seo_backend,
                                    sitemap_backend=seo_backend, rust_command=rust_command)
            # Validate every destination before installing any prepared page.
            for path in stage.rglob('*'):
                relative = path.relative_to(stage)
                if relative == Path('manifest.json'):
                    continue
                target = site / relative
                if target.is_symlink() or not target.resolve().is_relative_to(site):
                    raise ValueError(f'Unsicheres Website-Ziel: {target}')
            for path in stage.rglob('*'):
                if path.is_file() and path.name != 'manifest.json':
                    target = site / path.relative_to(stage)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, target)
            # Website changes invalidate the full-build shortcut, never river checkpoints.
            (root / '.native-noop-state.json').unlink(missing_ok=True)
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
        count = refresh(args.output, args.pbf_input, source=args.web_assets,
                        osmium=args.osmium_command, site_url=args.site_url, rust_command=args.rust_command)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'Website-Aktualisierung fehlgeschlagen: {exc}')
        return 1
    print(f'Website aktualisiert: {args.output / "site"}; {count} Gewässerseiten; kein PBF-Import, kein Rendering.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
