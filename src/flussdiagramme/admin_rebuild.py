"""Isolated native single-river rebuilds and recoverable snapshot publication."""
import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile

from .detail_io import write_gzip_json
from .build_locks import build_lock_paths
from .admin_reports import entry_key, identity, read_json, safe_file


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(',', ':'))
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, path)


def digest(path):
    value = sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(part)
    return value.hexdigest()


def base_state(root):
    return {name: digest(safe_file(root, name)) for name in
            ('site/manifest.json', 'site/catalogue.geojson', 'build-report.json')}


def input_state(paths):
    result = []
    for path in paths:
        path = Path(path).resolve(strict=True)
        if not path.is_file():
            raise ValueError('PBF-Eingabe muss eine Datei sein')
        st = path.stat()
        result.append([str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns])
    return result


@contextmanager
def build_lock(root, exclusive=False):
    with ExitStack() as stack:
        for path in build_lock_paths(root):
            if path.is_symlink():
                raise ValueError('Build-Sperre darf kein Symlink sein')
            stream = stack.enter_context(path.open('a+b'))
            try:
                fcntl.flock(stream, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Der Build wird gerade verwendet. Auftrag später erneut starten.') from None
        yield


def subject(ident):
    if isinstance(ident, str) and ident.startswith('waterbody:') and identity(ident.split(':', 1)[1]):
        return 'waterbody', ident.split(':', 1)[1]
    if identity(ident):
        return 'river', ident
    raise ValueError('Ungültige Gewässerkennung')


def publication_targets(ident):
    kind, canonical = subject(ident)
    if kind == 'waterbody':
        return ['site', 'build-report.json', '.native-noop-state.json', 'waterbodies/.native-waterbodies-state.json']
    return ['site', f'rivers/{canonical}', 'build-report.json', '.native-noop-state.json']


def candidate(directory, ident):
    kind, canonical = subject(ident)
    output = directory / 'candidate'
    report = read_json(safe_file(output, 'build-report.json'))
    if kind == 'waterbody':
        if not report.get('completed'):
            raise ValueError('Wasserflächen-Neuberechnung nicht vollständig abgeschlossen')
        manifest = read_json(safe_file(output, 'site/manifest.json'))
        entries = [entry for entry in manifest['rivers'] if entry_key(entry) == ident]
        if len(entries) != 1:
            raise ValueError('Neuberechnung benötigt genau eine zugeordnete Wasserfläche')
        for artifact in ('river_json', 'geojson', 'svg'):
            safe_file(output / 'site', entries[0]['artifacts'][artifact])
        return output, manifest, entries[0], dict(river_id=canonical, entity_kind='waterbody', name=entries[0]['name'], status='ok')
    rows = [r for r in report.get('rivers', []) if (r.get('river_id') or r.get('wikidata_id')) == ident]
    if len(rows) != 1 or rows[0].get('status') != 'ok' or not report.get('completed'):
        reason = (rows[0].get('error') or rows[0].get('message')) if rows else 'Gewässer fehlt im Ergebnis'
        raise ValueError(f'Neuberechnung nicht erfolgreich: {reason}. '
                         'Bei geänderter Gewässerkennung bitte make incremental für die gesamte Region ausführen.')
    manifest = read_json(safe_file(output, 'site/manifest.json'))
    entries = [e for e in manifest['rivers'] if entry_key(e) == ident]
    if len(entries) != 1:
        raise ValueError('Neuberechnung benötigt genau einen veröffentlichten Flusslauf')
    for kind in ('river_json', 'geojson', 'svg'):
        safe_file(output / 'site', entries[0]['artifacts'][kind])
    return output, manifest, entries[0], rows[0]


def rebuild(root, directory, ident, paths, command, runtime, *, osmium='osmium', budget='auto', layout='metro', scale='uniform'):
    from .native_memory import parse_budget, resolve_budget
    from .system_memory import available_memory_mib
    kind, _ = subject(ident)
    if not (root / '.native-build.json').is_file():
        raise ValueError('Neuberechnung benötigt einen vorhandenen nativen Build')
    if not paths:
        raise ValueError('PBF-Dateien beim Konsolenstart mit --pbf-input angeben')
    if kind == 'waterbody':
        from .admin_waterbody_rebuild import rebuild as rebuild_waterbody
        return rebuild_waterbody(root, directory, ident, paths, command, runtime,
                                 osmium=osmium, budget=budget)
    mib, _ = resolve_budget(parse_budget(budget), available_memory_mib() if budget == 'auto' else None)
    before = base_state(root)
    tools = {str(Path(p).resolve(strict=True)): digest(Path(p)) for p in (command, runtime)}
    inputs = input_state(paths)
    arguments = [str(command), '--native-build', '--runtime-config', str(runtime),
                 '--output', str(directory / 'candidate'), '--river-id', ident,
                 '--osmium-command', osmium, '--jobs', '1', '--batch-size', '1',
                 '--native-cache-mib', str(mib), '--areas', '--waterbodies', '--publication',
                 '--layout-preset', layout, '--vertical-scale', scale]
    for path in paths:
        arguments += ['--pbf-input', str(path)]
    print(f'Neuberechnung {ident}; vorhandener Build bleibt bis zur Übernahme unverändert.', flush=True)
    with (directory / 'native-report.json').open('wb') as report:
        result = subprocess.run(arguments, stdout=report, check=False)
    if result.returncode not in (0, 2):
        raise ValueError(f'Nativer Build fehlgeschlagen (Status {result.returncode})')
    output, _, entry, _ = candidate(directory, ident)
    if (inputs != input_state(paths) or before != base_state(root)
            or any(digest(Path(p)) != value for p, value in tools.items())):
        raise ValueError('PBF oder Ausgangsbuild während der Neuberechnung geändert; Ergebnis nicht übernehmbar')
    for kind, name in [('river_json', 'river.json'), ('geojson', 'river.geojson'), ('svg', 'preview.svg')]:
        shutil.copyfile(safe_file(output / 'site', entry['artifacts'][kind]), directory / name)
    # Bind every native result used during adoption, not just the displayed SVG.
    files = {str(p.relative_to(output)): digest(p) for p in output.rglob('*') if p.is_file() and not p.name.endswith('.lock')}
    write_json(directory / 'rebuild.json', dict(schema_version=1, root=str(root), identity=ident,
        base=before, inputs=inputs, files=files, tools=tools, created=datetime.now(timezone.utc).isoformat()))
    print('Neuberechnung abgeschlossen. Vorschau und Modell sind bereit zur Prüfung.', flush=True)


def clone_tree(source, target):
    def reject_links(path, names):
        if any((Path(path) / name).is_symlink() for name in names):
            raise ValueError('Snapshot enthält einen Symlink; Übernahme abgebrochen')
        return []
    shutil.copytree(source, target, copy_function=os.link, ignore=reject_links)


def refresh_waterbodies(site, old_site, fresh_site, manifest, fresh_manifest, catalogue, fresh_catalogue, ident, command):
    """Merge only this river's connections; recompute affected radial diagrams."""
    from .connected_waterbodies import write_waterbody_diagram, _update_waterbody_search
    old = {entry_key(e): e for e in manifest['rivers'] if e.get('entity_kind') == 'waterbody'}
    features = {entry_key(f.get('properties', {})): f for f in catalogue['features']}
    fresh_features = {entry_key(f.get('properties', {})): f for f in fresh_catalogue['features']}
    rivers = {entry_key(e): e for e in manifest['rivers'] if e.get('entity_kind') != 'waterbody'}
    fallback = {entry_key(f.get('properties', {})): f.get('geometry') for f in catalogue['features']
                if f.get('properties', {}).get('entity_kind') != 'waterbody'}
    def objects(entry):
        return {(kind, value) for kind in ('osm_relation_ids', 'osm_way_ids') for value in entry.get(kind, [])}
    updates = {}
    for entry in fresh_manifest['rivers']:
        if entry.get('entity_kind') != 'waterbody':
            continue
        matches = [e for e in old.values() if objects(e) & objects(entry)]
        if len(matches) > 1:
            raise ValueError('Wasserfläche im vorhandenen Build nicht eindeutig zuordenbar')
        chosen = (matches[0].get('river_id') or matches[0].get('wikidata_id')) if matches else entry_key(entry).split(':')[-1]
        if not matches and chosen in rivers:
            refs = entry.get('osm_relation_ids', [])
            chosen = 'R' + str(refs[0]) if refs else 'W' + str(entry['osm_way_ids'][0])
        key = 'waterbody:' + chosen
        if key in updates:
            raise ValueError('Mehrere neue Wasserflächen passen zu derselben vorhandenen Wasserfläche')
        updates[key] = (entry, fresh_features.get(entry_key(entry)))
    affected = set(updates) | {key for key, e in old.items() if ident in e.get('connected_river_ids', [])}
    for key in sorted(affected):
        previous = old.get(key)
        fresh, feature = updates.get(key, (None, None))
        entry = dict(fresh or previous)
        canonical = key.split(':', 1)[1]
        source = fresh_site if fresh else old_site
        model = read_json(safe_file(source, entry['artifacts']['river_json']))
        geojson = model.pop('geojson', None) or read_json(safe_file(source, entry['artifacts']['geojson']))
        connections = {}
        if previous:
            prior = read_json(safe_file(old_site, previous['artifacts']['river_json']))
            connections.update((c['river_id'], c) for c in prior['connections'] if c['river_id'] != ident)
        if fresh:
            connections.update((c['river_id'], c) for c in model['connections'])
        manifest['rivers'] = [e for e in manifest['rivers'] if entry_key(e) != key]
        catalogue['features'] = [f for f in catalogue['features'] if entry_key(f.get('properties', {})) != key]
        body = site / 'waterbodies' / canonical
        if body.exists():
            shutil.rmtree(body)
        if not connections:
            continue
        body.mkdir(parents=True)
        feature = json.loads(json.dumps(feature or features[key]))
        model.update(river_id=canonical, connections=sorted(connections.values(), key=lambda c: c['river_id']))
        feature['id'] = canonical
        feature['properties']['river_id'] = canonical
        for part in geojson['features']:
            part['properties']['river_id'] = canonical
        entry.update(river_id=canonical, connected_river_ids=sorted(connections), diagram_available=True)
        entry['artifacts'] = dict(river_json=f'waterbodies/{canonical}/waterbody.json',
            geojson=f'waterbodies/{canonical}/{canonical}.geojson')
        entry['artifacts']['svg'] = write_waterbody_diagram(model, feature['geometry'], site, rivers,
            fallback_geometries=fallback, backend='rust', rust_command=command)
        _update_waterbody_search(entry, model)
        write_json(body / 'waterbody.json', model)
        write_json(body / f'{canonical}.geojson', geojson)
        manifest['rivers'].append(entry)
        catalogue['features'].append(feature)
    return sorted(affected)


def check_river_identity(ident, fresh, manifest, fresh_catalogue):
    """A single replacement cannot safely transfer OSM objects between river IDs."""
    fields = ('osm_way_ids', 'osm_relation_ids')
    old = next((e for e in manifest['rivers'] if entry_key(e) == ident), {})
    for field in fields:
        before, after = set(old.get(field, [])), set(fresh.get(field, []))
        for changed, entries in (
            (after - before, manifest['rivers']),
            (before - after, (f['properties'] for f in fresh_catalogue['features'])),
        ):
            if not changed:
                continue
            for other in entries:
                if other.get('entity_kind') == 'waterbody' or changed.isdisjoint(other.get(field, [])):
                    continue
                other_id = entry_key(other)
                if other_id and other_id != ident:
                    raise ValueError(
                        f'OSM-Zuordnung zwischen {ident} und {other_id} geändert. '
                        'Bitte make incremental für die gesamte Region ausführen.')


def bundle_preview(site, entry, compressed=False):
    """Convert only newly created, private preview files before installing the snapshot."""
    artifacts = entry['artifacts']
    path = safe_file(site, artifacts['river_json'])
    geometry = safe_file(site, artifacts['geojson'])
    model = read_json(path)
    model['geojson'] = read_json(geometry)
    if entry.get('entity_kind') == 'waterbody':
        from shapely.geometry import shape
        polygon, = [f['geometry'] for f in model['geojson']['features']
                    if (f.get('geometry') or {}).get('type') in ('Polygon', 'MultiPolygon')]
        center = shape(polygon).centroid
        model['diagram']['center'] = [center.x, center.y]
    if compressed:
        write_gzip_json(path.with_name(path.name + '.gz'), model)
        path.unlink()
        artifacts['river_json'] += '.gz'
    else:
        write_json(path, model)
    geometry.unlink()
    for key in ('svg', 'standalone_svg'):
        if artifacts.get(key):
            safe_file(site, artifacts[key]).unlink()
    entry['artifacts'] = dict(river_json=artifacts['river_json'], browser_diagram=True)


def prepare_snapshot(root, preview, stage, ident, command):
    from .catalogue_tiles import write_web_catalogue
    from .web_assets import build_object_index, build_seo_files, content_version, DEFAULT_SITE_URL
    output, fresh_manifest, fresh_entry, row = candidate(preview, ident)
    entity_kind, canonical_id = subject(ident)
    group = 'waterbodies' if entity_kind == 'waterbody' else 'rivers'
    old_site, site, fresh_site = root / 'site', stage / 'new/site', output / 'site'
    if old_site.is_symlink():
        raise ValueError('Website-Ausgabe darf kein Symlink sein')
    manifest = read_json(old_site / 'manifest.json')
    compressed = any(e.get('artifacts', {}).get('river_json', '').endswith('.gz') for e in manifest['rivers'])
    bundled = any(e.get('artifacts', {}).get('browser_diagram') for e in manifest['rivers'])
    fresh_catalogue = read_json(fresh_site / 'catalogue.geojson')
    if entity_kind == 'river':
        check_river_identity(ident, fresh_entry, manifest, fresh_catalogue)
    clone_tree(old_site, site)
    catalogue = read_json(old_site / 'catalogue.geojson')
    # Reject unexpected artifact layouts before touching any published file.
    for kind, relative in fresh_entry['artifacts'].items():
        if safe_file(fresh_site, relative).parent != (fresh_site / group / canonical_id).resolve():
            raise ValueError('Unerwarteter Artefaktpfad in der Neuberechnung')
    target = site / group / canonical_id
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(fresh_site / group / canonical_id, target)
    manifest['rivers'] = [e for e in manifest['rivers'] if entry_key(e) != ident] + [fresh_entry]
    replacement = [f for f in fresh_catalogue['features'] if entry_key(f.get('properties', {})) == ident]
    if len(replacement) != 1:
        raise ValueError('Neuberechnung enthält keine eindeutige Kataloggeometrie')
    catalogue['features'] = [f for f in catalogue['features'] if entry_key(f.get('properties', {})) != ident] + replacement
    affected = ([ident] if entity_kind == 'waterbody' else refresh_waterbodies(site, old_site, fresh_site, manifest, fresh_manifest,
                                   catalogue, fresh_catalogue, ident, command))
    if bundled:
        changed = {ident, *affected}
        for entry in manifest['rivers']:
            if entry_key(entry) in changed:
                bundle_preview(site, entry, compressed)
    boxes = [f['bbox'] for f in catalogue['features'] if f.get('bbox')]
    if boxes:
        catalogue['bbox'] = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    manifest['rivers'].sort(key=lambda e: (entry_key(e) or ''))
    write_json(site / 'manifest.json', manifest)
    write_json(site / 'catalogue.geojson', catalogue)
    # Generators may overwrite files: detach all such hard links in the clone.
    index = site / 'object-index'
    if index.exists():
        shutil.rmtree(index)
    for directory in ('rivers', 'waterbodies'):
        for path in (site / directory).glob('*.html'):
            path.unlink()
    for path in [site / 'rivers.html', site / 'statistik.html', site / 'robots.txt', *site.glob('sitemap*.xml')]:
        path.unlink(missing_ok=True)
    for name in ('index.html', 'impressum.html', 'datenschutz.html'):
        path = site / name
        content = path.read_bytes()
        path.unlink(); path.write_bytes(content)
    from .web_assets import OSM_DATA_MARKERS
    legal = site / 'impressum.html'
    legal_html = legal.read_text(encoding='utf-8')
    if all(marker in legal_html for marker in OSM_DATA_MARKERS):
        proof = read_json(preview / 'rebuild.json')
        sources = ', '.join(escape(Path(row[0]).name) for row in proof['inputs'])
        note = (f'<p>Teilaktualisierung: Gewässer {escape(ident)} wurde einzeln aus '
                f'{sources} neu berechnet. Die ursprünglichen Exportangaben gelten für '
                'den übrigen Gewässerbestand.</p>')
        legal.write_text(legal_html.replace(OSM_DATA_MARKERS[1], note + OSM_DATA_MARKERS[1]), encoding='utf-8')
    versions = {name: content_version((site / name).read_bytes()) for name in ('app.css', 'favicon.svg')}
    # Preserve the installed canonical origin instead of assuming a custom site is production.
    class Canonical(HTMLParser):
        value = None
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'link' and 'canonical' in attrs.get('rel', '').split():
                self.value = attrs.get('href')
    canonical = Canonical()
    canonical.feed((site / 'index.html').read_text(encoding='utf-8'))
    origin = canonical.value or DEFAULT_SITE_URL
    print('Suchindex, Kartenkacheln, Objektindex und Gewässerseiten aktualisieren.', flush=True)
    write_web_catalogue(catalogue, manifest, site, backend='rust', rust_command=command, input_files=True)
    build_object_index(site, manifest['rivers'], backend='rust', rust_command=command)
    build_seo_files(site, versions, origin, html_backend='rust', sitemap_backend='rust', rust_command=command)
    if entity_kind == 'river':
        if bundled:
            working = stage / 'new/rivers' / ident
            working.mkdir(parents=True)
            detail = working / ('river.json.gz' if compressed else 'river.json')
            os.link(target / detail.name, detail)
            row['files'] = [dict(path=f'rivers/{ident}/{detail.name}', bytes=detail.stat().st_size, sha256=digest(detail))]
        else:
            shutil.copytree(output / 'rivers' / ident, stage / 'new/rivers' / ident)
        # A one-target cache signature has different link scope. Force the normal build to recheck it.
        (stage / 'new/rivers' / ident / '.native-build-state.json').unlink(missing_ok=True)
    report = read_json(root / 'build-report.json')
    if entity_kind == 'river':
        report['rivers'] = [r for r in report.get('rivers', []) if (r.get('river_id') or r.get('wikidata_id')) != ident] + [row]
    update = dict(identity=ident, waterbodies=affected, preview_job=preview.name, published=datetime.now(timezone.utc).isoformat(),
                  inputs=read_json(preview / 'rebuild.json')['inputs'])
    report.setdefault('admin_updates', []).append(update)
    if entity_kind == 'river':
        report['summary']['requested'] = len(report['rivers'])
        report['summary']['rendered'] = sum(r.get('status') == 'ok' for r in report['rivers'])
        report['summary']['failed'] = sum(r.get('status') == 'error' for r in report['rivers'])
    write_json(stage / 'new/build-report.json', report)
    return update


def journal_path(root):
    return root.parent / f'.{root.name}-admin-transaction.json'


def remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def recover(root):
    """Caller holds the exclusive native locks; rollback an interrupted install."""
    journal = journal_path(root)
    if journal.is_symlink():
        raise ValueError('Übernahmejournal darf kein Symlink sein')
    if not journal.exists():
        return
    data = read_json(journal)
    ident = data.get('identity')
    stage = Path(data.get('stage', ''))
    allowed = publication_targets(ident)
    if (data.get('root') != str(root) or data.get('targets') != allowed
            or stage.parent != root.parent or not stage.name.startswith(f'.{root.name}-admin-stage-')
            or stage.is_symlink()):
        raise ValueError('Ungültiger Übernahmebestand; keine Dateien verändert')
    if data.get('phase') != 'committed':
        for relative in reversed(allowed):
            backup, target = stage / 'old' / relative, root / relative
            if backup.exists():
                remove(target); target.parent.mkdir(parents=True, exist_ok=True); os.replace(backup, target)
            elif relative not in data['original'] and not (stage / 'new' / relative).exists():
                remove(target)
    if stage.exists():
        shutil.rmtree(stage)
    journal.unlink()


def install(root, stage, ident):
    targets = publication_targets(ident)
    for relative in targets:
        target = root / relative
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ValueError('Unsicheres Übernahmeziel')
    data = dict(root=str(root), stage=str(stage), identity=ident, targets=targets,
                original=[r for r in targets if (root / r).exists()], phase='installing')
    write_json(journal_path(root), data)
    try:
        for relative in targets:
            target, backup, source = root / relative, stage / 'old' / relative, stage / 'new' / relative
            if target.exists():
                backup.parent.mkdir(parents=True, exist_ok=True); os.replace(target, backup)
            if source.exists():
                target.parent.mkdir(parents=True, exist_ok=True); os.replace(source, target)
        data['phase'] = 'committed'
        write_json(journal_path(root), data)
    except BaseException:
        recover(root)
        raise
    recover(root)


def verify_preview(root, preview, ident, command):
    proof = read_json(safe_file(preview, 'rebuild.json'))
    if proof.get('schema_version') != 1 or proof.get('root') != str(root) or proof.get('identity') != ident:
        raise ValueError('Vorschau gehört nicht zu diesem Build und Gewässer')
    if proof['base'] != base_state(root):
        raise ValueError('Ausgangsbuild seit der Vorschau geändert; Gewässer erneut berechnen')
    for name, expected in proof.get('subject_files', {}).items():
        if digest(safe_file(root, name)) != expected:
            raise ValueError('Wasserflächen-Daten seit der Vorschau geändert; erneut berechnen')
    if proof['inputs'] != input_state([v[0] for v in proof['inputs']]):
        raise ValueError('PBF seit der Vorschau geändert; Gewässer erneut berechnen')
    if str(Path(command).resolve()) not in proof.get('tools', {}):
        raise ValueError('Rust-Worker seit der Vorschau geändert')
    if any(digest(Path(p)) != value for p, value in proof['tools'].items()):
        raise ValueError('Rust-Worker oder Runtime-Konfiguration seit der Vorschau geändert')
    for name, expected in proof['files'].items():
        if digest(safe_file(preview / 'candidate', name)) != expected:
            raise ValueError('Ergebnisdateien seit der Vorschau geändert')
    return proof


def publish(root, preview, ident, command):
    with build_lock(root, exclusive=True):
        recover(root)
        proof = verify_preview(root, preview, ident, command)
        stage = Path(tempfile.mkdtemp(prefix=f'.{root.name}-admin-stage-', dir=root.parent))
        targets = publication_targets(ident)
        try:
            write_json(journal_path(root), dict(root=str(root), stage=str(stage), identity=ident, targets=targets,
                       original=[r for r in targets if (root / r).exists()], phase='preparing'))
            update = prepare_snapshot(root, preview, stage, ident, command)
            if proof != verify_preview(root, preview, ident, command):
                raise ValueError('Vorschaubestand während der Vorbereitung geändert')
            install(root, stage, ident)
            return update
        except BaseException:
            if journal_path(root).exists():
                recover(root)
            raise
        finally:
            if not journal_path(root).exists() and stage.exists():
                shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--job-dir', type=Path, required=True)
    parser.add_argument('--river-id', required=True)
    parser.add_argument('--rust-command', type=Path, required=True)
    parser.add_argument('--runtime-config', type=Path)
    parser.add_argument('--pbf-input', type=Path, action='append', default=[])
    parser.add_argument('--osmium-command', default='osmium')
    parser.add_argument('--native-cache-mib', default='auto')
    parser.add_argument('--layout', choices=('metro', 'compact', 'wide'), default='metro')
    parser.add_argument('--scale', choices=('uniform', 'proportional'), default='uniform')
    parser.add_argument('--publish-from', type=Path)
    args = parser.parse_args(argv)
    def interrupted(*_):
        raise InterruptedError('Auftrag abgebrochen')
    signal.signal(signal.SIGTERM, interrupted)
    try:
        root = args.output.resolve(strict=True)
        directory = args.job_dir.resolve(strict=True)
        if args.publish_from:
            update = publish(root, args.publish_from.resolve(strict=True), args.river_id, args.rust_command)
            write_json(directory / 'published.json', update)
            print('Gewässer und abhängige Veröffentlichungsdaten übernommen.', flush=True)
        else:
            with build_lock(root):
                rebuild(root, directory, args.river_id, args.pbf_input, args.rust_command, args.runtime_config,
                        osmium=args.osmium_command, budget=args.native_cache_mib, layout=args.layout, scale=args.scale)
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f'Fehler: {exc}', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
