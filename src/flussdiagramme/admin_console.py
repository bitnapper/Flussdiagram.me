"""Local-only console for existing builds, SVG previews and reviewed exports."""
import argparse
from hashlib import sha256
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import math
import mimetypes
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import sys
import threading
import re
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser

from .detail_io import read_json
from .admin_deferrals import deferrals
from .admin_jobs import JobManager
from .admin_reports import AdminProject, bounds, needs_review, report_source, safe_file
from .admin_config import ConfigEditor, ConfigConflict, editor_state, effective, pbf_inventory
from .admin_regions import GeofabrikRegions


SEVERITY = {name: index for index, name in enumerate((
    "error", "conflict", "review_required", "review", "unavailable", "deferred", "warning", "ready", "published", "existing"))}


def public(row):
    entry = {k: v for k, v in row.items() if k not in {'search', 'details', 'osm'}}
    for kind in ('relation', 'way', 'node'):
        ids = row.get('osm', {}).get(f'osm_{kind}_ids', [])
        if ids:
            entry['osm_identifier'] = f'OSM {kind}/{ids[0]}'
            break
    return entry


def standalone_svg(site, path):
    """The sandboxed admin preview cannot fetch the shared website CSS."""
    svg = path.read_bytes()
    marker = b'<!--diagram-style-->'
    if marker not in svg:
        return svg
    instruction = re.search(
        rb'^<\?xml-stylesheet type="text/css" href="\.\./\.\./(diagram-([0-9a-f]{16})\.css)"\?>$', svg, re.M)
    if not instruction:
        raise ValueError('Ungültiger Stylesheet-Verweis im Diagramm')
    css = safe_file(site, instruction[1].decode('ascii')).read_bytes()
    if sha256(css).hexdigest()[:16] != instruction[2].decode('ascii') or b'<' in css or b'&' in css:
        raise ValueError('Ungültiges Diagramm-Stylesheet')
    return svg.replace(instruction[0], b'', 1).replace(marker, b'<style>' + css + b'</style>', 1)


class AdminServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, project, jobs, port=8765, *, config=None):
        super().__init__(('127.0.0.1', port), Handler)
        self.project, self.jobs, self.config = project, jobs, config
        self.write_lock = threading.Lock()
        self.open_build = None
        self.regions = GeofabrikRegions((getattr(jobs, 'project_root', None) or project.root.parent)
                                       / 'var/cache/geofabrik-regions.json')
        self.token = secrets.token_urlsafe(32)
        self.origin = f'http://127.0.0.1:{self.server_port}'
        self.hosts = {f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}

    def save_config(self, revision, updates):
        replacement = None

        def prepare(output):
            nonlocal replacement
            root = (self.jobs.project_root / output).resolve()
            if root == self.project.root:
                return
            with self.jobs.condition:
                if self.jobs.stopping or any(j['status'] in {'running', 'queued'} for j in self.jobs.jobs.values()):
                    raise ValueError('Vor dem Ordnerwechsel laufende und wartende Aufträge abschließen oder abbrechen.')
                self.jobs.flush_pending()
            replacement = self.open_build(root)

        try:
            result = self.config.save(revision, updates, prepare_output=prepare if self.open_build else None)
        except BaseException:
            if replacement:
                replacement.close()
            raise
        if replacement:
            previous = self.jobs
            self.jobs, self.project, self.config = replacement, replacement.project, replacement.config
            # A stale tab must never submit a job against the newly selected build.
            self.token = secrets.token_urlsafe(32)
            previous.close()
            result.update(self.config.snapshot(), output_changed=True)
        return result

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, content_type='application/json; charset=utf-8', *, download=None, svg=False):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode() if content_type.startswith('application/json') else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        # OSM browser tile requests require a Referer; cross-origin sends only the origin.
        # https://operations.osmfoundation.org/policies/tiles/
        self.send_header('Referrer-Policy', 'no-referrer' if svg else 'strict-origin-when-cross-origin')
        self.send_header('Content-Security-Policy', "sandbox; default-src 'none'; style-src 'unsafe-inline'" if svg else
            "default-src 'self'; connect-src 'self' http://127.0.0.1:8111/load_object; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://tile.openstreetmap.org; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if download:
            download = re.sub(r'[^A-Za-z0-9._-]', '_', download)
            self.send_header('Content-Disposition', f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def allowed_host(self):
        if self.headers.get('Host') not in self.server.hosts:
            self.send(403, {'error': 'Nur lokaler Zugriff erlaubt'})
            return False
        return True

    def file(self, path, *, tail=False):
        if tail:
            with path.open('rb') as stream:
                stream.seek(max(0, path.stat().st_size - 65536))
                body = stream.read(65536).decode('utf-8', 'replace')
            self.send(200, body, 'text/plain; charset=utf-8')
        else:
            kind = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            self.send(200, path.read_bytes(), kind, svg=path.suffix == '.svg',
                      download=None if path.suffix == '.svg' else path.name)

    def do_GET(self):
        if not self.allowed_host():
            return
        path = unquote(urlsplit(self.path).path)
        query = {k: v[-1] for k, v in parse_qs(urlsplit(self.path).query).items()}
        project = self.server.project
        try:
            if path == '/':
                page = files('flussdiagramme.resources').joinpath('admin/index.html').read_text(encoding='utf-8')
                self.send(200, page.replace('__TOKEN__', self.server.token), 'text/html; charset=utf-8')
            elif path == '/assets/osm-editor.js':
                body = files('flussdiagramme.resources').joinpath('web/osm-editor.js').read_bytes()
                self.send(200, body, 'text/javascript; charset=utf-8')
            elif path in {'/assets/admin.js', '/assets/admin.css', '/assets/admin-config.js'}:
                name = path.rsplit('/', 1)[1]
                body = files('flussdiagramme.resources').joinpath('admin', name).read_bytes()
                self.send(200, body, 'text/javascript; charset=utf-8' if name.endswith('.js') else 'text/css; charset=utf-8')
            elif path in {'/vendor/leaflet.js', '/vendor/leaflet.css'}:
                name = path.rsplit('/', 1)[1]
                body = files('flussdiagramme.resources').joinpath('web/vendor', name).read_bytes()
                self.send(200, body, 'text/javascript; charset=utf-8' if name.endswith('.js') else 'text/css; charset=utf-8')
            elif path == '/api/pbf/status':
                from .admin_pbf import update_status
                if not self.server.jobs.pbf_update_enabled:
                    raise ValueError('PBF-Update nicht verfügbar')
                self.send(200, update_status(self.server.jobs.project_root / 'var/pbf', query['name'], query['revision']))
            elif path == '/api/summary':
                project.reload()
                with project.lock:
                    used_sources = {row['source'] for row in project.rows}
                    reports = [report_source(path) for path in project.report_paths]
                    sources = list(dict.fromkeys(source for source in [*reports, *sorted(used_sources)]
                                                 if source in used_sources))
                    warnings = [*project.warnings, *project.qa.state_errors.values()]
                    if recovery_warning := self.server.jobs.recovery_warning:
                        warnings.append(recovery_warning)
                    self.send(200, dict(build=str(project.root), site=str(project.site),
                        problems=sum(needs_review(r) for r in project.rows),
                        counts=dict(Counter(r['status'] for r in project.rows)),
                        sources=sources, warnings=warnings, recovery_warning=recovery_warning,
                        total=len(project.rows), unmapped=sum(not r['bbox'] for r in project.rows),
                        rebuild_enabled=self.server.jobs.rebuild_enabled,
                        build_enabled=self.server.jobs.build_enabled,
                        upload_enabled=self.server.jobs.upload_enabled,
                        upload_source=str(project.site),
                        pbf_update_enabled=self.server.jobs.pbf_update_enabled,
                        pbf_files=pbf_inventory(self.server.jobs.project_root / 'var/pbf') if self.server.jobs.project_root else [],
                        pbf_directory=str(self.server.jobs.project_root / 'var/pbf') if self.server.jobs.project_root else None))
            elif path == '/api/deferrals':
                self.send(200, deferrals(project, query.get('id')))
            elif path == '/api/qa':
                self.send(200, project.qa_page(query))
            elif path == '/api/records':
                offset = max(0, int(query.get('offset', '0')))
                limit = min(200, max(1, int(query.get('limit', '100'))))
                page, extent = [], None
                total = unmapped = 0
                for row in project.iter_filtered(query):
                    if total >= offset and len(page) < limit:
                        page.append(public(row))
                    total += 1
                    box = row['bbox']
                    if not box:
                        unmapped += 1
                    elif extent is None:
                        extent = list(box)
                    else:
                        extent[0] = min(extent[0], box[0])
                        extent[1] = min(extent[1], box[1])
                        extent[2] = max(extent[2], box[2])
                        extent[3] = max(extent[3], box[3])
                self.send(200, dict(total=total, unmapped=unmapped, bbox=extent, rows=page))
            elif path == '/api/map':
                view = bounds([float(v) for v in query.get('bounds', '-180,-90,180,90').split(',')])
                if view is None:
                    raise ValueError('Ungültiger Kartenausschnitt')
                zoom = float(query.get('zoom', '6'))
                if not math.isfinite(zoom) or not 0 <= zoom <= 22:
                    raise ValueError('Ungültige Zoomstufe')
                cell = 360 / (2 ** min(zoom + 3, 22))
                groups = {}
                for row in project.iter_filtered(query):
                    box = row['bbox']
                    if not box or box[2] < view[0] or box[0] > view[2] or box[3] < view[1] or box[1] > view[3]:
                        continue
                    lon, lat = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                    key = (math.floor(lon / cell), math.floor(lat / cell))
                    item = groups.setdefault(key, dict(lon=0, lat=0, count=0, key=row['key'], name=row['name'], status=row['status']))
                    if SEVERITY.get(row['status'], 99) < SEVERITY.get(item['status'], 99):
                        item.update(key=row['key'], name=row['name'], status=row['status'])
                    for severity, count in row.get('qa_counts', {}).items():
                        counts = item.setdefault('qa_counts', {})
                        counts[severity] = counts.get(severity, 0) + count
                    item['lon'] += lon
                    item['lat'] += lat
                    item['count'] += 1
                self.send(200, dict(type='FeatureCollection', features=[dict(type='Feature',
                    geometry=dict(type='Point', coordinates=[g['lon'] / g['count'], g['lat'] / g['count']]),
                    properties={k: v for k, v in g.items() if k not in {'lon', 'lat'}}) for g in groups.values()]))
            elif path == '/api/object':
                self.send(200, project.detail(query.get('key')))
            elif path == '/api/config':
                self.send(200, self.server.config.snapshot() if self.server.config else {'enabled': False})
            elif path == '/api/regions':
                self.send(200, self.server.regions.listing(refresh=query.get('refresh') == '1'))
            elif path == '/api/quickstatements':
                self.send(200, self.server.jobs.collected_statements())
            elif path == '/api/jobs':
                self.send(200, self.server.jobs.listing(include_state=query.get('state') == '1'))
            elif path == '/api/settings':
                self.send(200, self.server.jobs.settings())
            elif path.startswith('/artifact/'):
                _, _, ident, kind = path.split('/')
                artifact = project.artifact(ident, kind)
                if kind == 'geojson' and project.entries[ident]['artifacts'].get('browser_diagram'):
                    self.send(200, read_json(artifact)['geojson'])
                elif kind == 'river_json' and artifact.suffix == '.gz':
                    self.send(200, read_json(artifact))
                elif kind == 'svg':
                    self.send(200, standalone_svg(project.site, artifact), 'image/svg+xml', svg=True)
                else:
                    self.file(artifact)
            elif path.startswith('/job/'):
                _, _, job_id, name = path.split('/')
                self.file(self.server.jobs.file(job_id, name), tail=name == 'output.log')
            else:
                self.send(404, {'error': 'Nicht gefunden'})
        except sqlite3.Error as exc:
            self.send(500, {'error': f'Fehler im lokalen QA-Index: {exc}'})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.send(400, {'error': str(exc)})

    def do_POST(self):
        if not self.allowed_host():
            return
        origin = self.headers.get('Origin')
        allowed_origins = {f'http://{host}' for host in self.server.hosts}
        if ((origin is not None and origin not in allowed_origins)
                or not secrets.compare_digest(self.headers.get('X-CSRF-Token', ''), self.server.token)):
            self.send(403, {'error': 'Ungültiger lokaler Zugriff'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16384 or self.headers.get_content_type() != 'application/json':
                raise ValueError('Kleine JSON-Anfrage erforderlich')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('JSON-Objekt erforderlich')
            with self.server.write_lock:
                if not secrets.compare_digest(self.headers.get('X-CSRF-Token', ''), self.server.token):
                    raise ConfigConflict('Build gewechselt. Seite neu laden.')
                self.post_action(body)
        except ConfigConflict as exc:
            self.send(409, {'error': str(exc)})
        except sqlite3.Error as exc:
            self.send(500, {'error': f'Fehler im lokalen QA-Index: {exc}'})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.send(400, {'error': str(exc)})

    def post_action(self, body):
        path = urlsplit(self.path).path
        if path == '/api/config':
            if not self.server.config or set(body) != {'revision', 'updates'}:
                raise ValueError('Build-Konfiguration ist nicht verfügbar oder Anfrage ungültig')
            result = self.server.save_config(body['revision'], body['updates'])
        elif path == '/api/deferrals':
            self.send(200, deferrals(self.server.project, body=body))
            return
        elif path in {'/api/qa/done', '/api/qa/hide', '/api/qa/unhide', '/api/qa/note'}:
            action = path.rsplit('/', 1)[1]
            if set(body) != ({'revision', 'id', 'note'} if action == 'note' else {'revision', 'id'}):
                raise ValueError('Ungültige QA-Anfrage')
            if not self.server.project.qa_change(action, body['revision'], body['id'], body.get('note', '')):
                raise ConfigConflict('Build-Bericht geändert. Bitte die Befunde neu laden.')
            self.send(200, {'ok': True})
            return
        elif path == '/api/pbf/delete' and set(body) == {'name', 'revision'}:
            result = self.server.jobs.delete_pbf(body['name'], body['revision'])
        elif path == '/api/settings' and set(body) == {'retention_days'}:
            result = self.server.jobs.save_settings(body['retention_days'])
        elif path == '/api/shutdown' and not body:
            self.server.jobs.prepare_shutdown()
            self.send(200, {'ok': True})
            threading.Thread(target=self.server.shutdown, name='admin-shutdown', daemon=True).start()
            return
        elif path == '/api/jobs':
            if set(body) - {'action', 'identity', 'options'}:
                raise ValueError('Unbekanntes Auftragsfeld')
            result = self.server.jobs.submit(body.get('action'), body.get('identity'), body.get('options'))
        elif path == '/api/quickstatements' and set(body) == {'id', 'selected'}:
            self.server.jobs.collect_export(body['id'], body['selected'])
            self.send(200, {'ok': True})
            return
        elif path == '/api/wikidata-osm-change' and set(body) in ({'id'}, {'id', 'qids'}):
            result = self.server.jobs.wikidata_osm_change(body['id'], body.get('qids'))
        elif path == '/api/cancel' and set(body) == {'id'}:
            self.server.jobs.cancel(body['id'])
            result = {'ok': True}
        else:
            self.send(404, {'error': 'Nicht gefunden'})
            return
        self.send(200 if path in {'/api/config', '/api/pbf/delete', '/api/settings', '/api/wikidata-osm-change'} else 202, result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Buildordner; Standard: BUILD_OUTPUT aus der Build-Konfiguration')
    parser.add_argument('--config', type=Path,
                        help='Build-Konfiguration; Standard: FLUSSDIAGRAMME_CONFIG oder config/build.local.conf im Projekt-Checkout')
    parser.add_argument('--project-root', type=Path, default=Path.cwd(),
                        help='Checkout mit Build-, PBF-Update- und Upload-Skripten; Standard: aktuelles Arbeitsverzeichnis')
    parser.add_argument('--report', type=Path, action='append', default=[], help='Zusätzliche CSV-/JSON-Prüftabelle; wiederholbar')
    parser.add_argument('--state-dir', type=Path,
                        help='Auftragsverzeichnis; Standard: var/tmp/admin/<Buildname> relativ zum Elternordner des Builds')
    parser.add_argument('--rust-command', type=Path, help='Rust-Worker für SVG-Vorschauen; sonst normale CLI-Auswahl')
    parser.add_argument('--pbf-input', type=Path, action='append', default=[], help='Lokale PBF für gezielte Neuberechnungen; wiederholbar')
    parser.add_argument('--runtime-config', type=Path, help='Native GEOS-/PROJ-Konfiguration für Neuberechnungen')
    parser.add_argument('--osmium-command', default='osmium')
    parser.add_argument('--native-cache-mib', default='auto', help='Speicherbudget der Neuberechnung: auto oder MiB')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('Ungültiger Port')
    jobs = server = None
    interrupted = False
    try:
        from .admin_rebuild import build_lock, journal_path, recover
        from .project_paths import default_config_path
        config_path = Path(args.config or os.environ.get('FLUSSDIAGRAMME_CONFIG')
                           or default_config_path(args.project_root))
        if args.output is None:
            try:
                content = config_path.read_text(encoding='utf-8')
            except FileNotFoundError:
                content = ''
            state = editor_state(content)
            if state['read_only'] or 'BUILD_OUTPUT' in state['dynamic']:
                raise ValueError(f'BUILD_OUTPUT kann aus {config_path} nicht eindeutig gelesen werden. '
                                 'Bitte einen festen Wert setzen oder --output angeben.')
            output = effective(state['values'])['BUILD_OUTPUT']
            if not output.strip() or os.path.normpath(output) in ('/', '.', '..'):
                raise ValueError('BUILD_OUTPUT muss ein eigener Build-Ausgabeordner sein')
            args.output = args.project_root / output

        def open_build(output, *, initialize=False):
            if args.state_dir and not initialize:
                raise ValueError('Ordnerwechsel benötigt eine Konsole ohne festes --state-dir.')
            output.mkdir(parents=True, exist_ok=True)
            root = output.resolve(strict=True)
            if journal_path(root).exists():
                with build_lock(root, exclusive=True):
                    recover(root)
            project = AdminProject(root, args.report, allow_missing=True)
            config = ConfigEditor(config_path, root, project_root=args.project_root)
            if initialize and config.initialize(root):
                print(f'Build-Konfiguration angelegt: {config.path}', flush=True)
            return JobManager(project, args.state_dir, args.rust_command, pbf_inputs=args.pbf_input,
                              runtime_config=args.runtime_config, osmium_command=args.osmium_command,
                              native_cache_mib=args.native_cache_mib, config=config, project_root=args.project_root)

        jobs = open_build(args.output, initialize=True)
        server = AdminServer(jobs.project, jobs, args.port, config=jobs.config)
        server.open_build = open_build
        print(f'Lokale Verwaltung: {server.origin}/', flush=True)
        if not args.no_browser:
            webbrowser.open(server.origin + '/')
        server.serve_forever()
    except KeyboardInterrupt:
        interrupted = True
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Fehler: {exc}\n')
    finally:
        # A second Ctrl+C must not interrupt job cancellation or release of the state lock.
        previous_handler = None
        if threading.current_thread() is threading.main_thread():
            previous_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            if server:
                server.server_close()
        finally:
            try:
                if server:
                    with server.write_lock:
                        server.jobs.close()
                elif jobs:
                    jobs.close()
            finally:
                if previous_handler is not None:
                    signal.signal(signal.SIGINT, previous_handler)
    if interrupted:
        print('\nVerwaltung beendet.', flush=True)


if __name__ == '__main__':
    main()
