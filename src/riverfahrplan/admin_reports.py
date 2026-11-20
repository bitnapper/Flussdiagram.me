"""Read-only build/report catalogue for the local administration console."""
import csv
import json
import math
from pathlib import Path
import re
import threading

IDENTITY = re.compile(r'[QRW][1-9][0-9]*\Z')
PROBLEMS = {'error', 'deferred', 'review_required', 'review', 'conflict', 'unavailable'}


def identity(value):
    return value if isinstance(value, str) and IDENTITY.fullmatch(value) else None


def safe_file(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError('Ungültiger Dateipfad')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Datei fehlt oder liegt außerhalb des gewählten Verzeichnisses')
    return path


def bounds(value):
    if (isinstance(value, list) and len(value) == 4
            and all(type(v) in (float, int) and math.isfinite(v) for v in value)):
        w, s, e, n = value
        if -180 <= w <= e <= 180 and -90 <= s <= n <= 90:
            return value
    return None


class JsonStream:
    """Decode one catalogue feature at a time, rather than retaining its geometry."""
    def __init__(self, stream, chunk=65536):
        self.stream, self.chunk, self.buffer, self.eof = stream, chunk, '', False

    def more(self, size=None):
        part = self.stream.read(size or self.chunk)
        self.eof = not part
        self.buffer += part

    def peek(self):
        self.buffer = self.buffer.lstrip()
        while not self.buffer and not self.eof:
            self.more()
            self.buffer = self.buffer.lstrip()
        return self.buffer[:1]

    def take(self, character):
        if self.peek() != character:
            raise ValueError('Ungültiger GeoJSON-Katalog')
        self.buffer = self.buffer[1:]

    def value(self):
        self.peek()
        size = self.chunk
        while True:
            try:
                value, end = json.JSONDecoder().raw_decode(self.buffer)
                if end == len(self.buffer) and not self.eof:
                    self.more()
                    continue
                self.buffer = self.buffer[end:]
                return value
            except json.JSONDecodeError:
                if self.eof:
                    raise ValueError('Unvollständiger GeoJSON-Katalog') from None
                self.more(size)
                size = min(size * 2, 4 * 1024 * 1024)


def catalogue_boxes(path, wanted):
    found = {}
    with path.open(encoding='utf-8') as stream:
        reader = JsonStream(stream)
        reader.take('{')
        while reader.peek() != '}':
            key = reader.value()
            reader.take(':')
            if key == 'features':
                reader.take('[')
                while reader.peek() != ']':
                    feature = reader.value()
                    if not isinstance(feature, dict):
                        raise ValueError('Ungültiges Katalogfeature')
                    properties = feature.get('properties') or {}
                    if not isinstance(properties, dict):
                        raise ValueError('Ungültige Katalogattribute')
                    key_id = identity(properties.get('river_id') or properties.get('wikidata_id') or feature.get('id'))
                    if key_id in wanted and bounds(feature.get('bbox')):
                        found[key_id] = feature['bbox']
                    if reader.peek() == ',':
                        reader.take(',')
                    elif reader.peek() != ']':
                        raise ValueError('Ungültige Featureliste')
                reader.take(']')
            else:
                reader.value()
            if reader.peek() == ',':
                reader.take(',')
            elif reader.peek() != '}':
                raise ValueError('Ungültiger GeoJSON-Katalog')
        reader.take('}')
    return found


def read_json(path):
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


class AdminProject:
    def __init__(self, output, reports=()):
        self.root = Path(output).resolve(strict=True)
        self.site = self.root / 'site' if (self.root / 'site/manifest.json').is_file() else self.root
        if not (self.site / 'manifest.json').is_file():
            raise ValueError('Kein Build mit manifest.json gefunden')
        self.report_paths = [Path(p).resolve(strict=True) for p in reports]
        self.lock = threading.RLock()
        self.entries, self.rows, self.warnings = {}, [], []
        self.stamp = None
        self.reload()

    def add_report(self, path):
        with self.lock:
            if path not in self.report_paths:
                self.report_paths.append(path)
            self.stamp = None

    def reload(self):
        with self.lock:
            paths = [self.site / 'manifest.json', self.root / 'build-report.json',
                     self.site / 'catalogue.geojson', *self.report_paths]
            stamp = [(str(p), p.stat().st_mtime_ns, p.stat().st_size) if p.is_file() else (str(p), None) for p in paths]
            if stamp == self.stamp:
                return
            manifest = read_json(paths[0])
            if not isinstance(manifest, dict) or not isinstance(manifest.get('rivers'), list):
                raise ValueError('Ungültiges Manifest')
            entries, rows, warnings = {}, {}, []
            for entry in manifest['rivers']:
                if not isinstance(entry, dict) or not isinstance(entry.get('artifacts', {}), dict):
                    raise ValueError('Ungültiger Manifest-Eintrag')
                key = identity(entry.get('river_id') or entry.get('wikidata_id'))
                if key is None or key in entries:
                    raise ValueError('Fehlende oder doppelte Gewässerkennung im Manifest')
                entries[key] = entry
                rows['object:' + key] = self.record('object:' + key, key, entry.get('name'), 'published', 'Build', '', entry.get('bbox'))
            if paths[1].is_file():
                report = read_json(paths[1])
                if not isinstance(report, dict) or not isinstance(report.get('rivers', []), list):
                    raise ValueError('Ungültiger Build-Bericht')
                if report.get('completed') is False:
                    warnings.append('Der letzte Build wurde nicht vollständig abgeschlossen.')
                for row in report.get('rivers', []):
                    if not isinstance(row, dict):
                        raise ValueError('Ungültiger Build-Eintrag')
                    key = identity(row.get('river_id') or row.get('wikidata_id'))
                    if not key:
                        continue
                    facts = row.get('facts') or {}
                    previous = rows.get('object:' + key, {})
                    error = row.get('error') or row.get('message') or row.get('reason') or ''
                    if isinstance(error, dict):
                        error = error.get('message') or json.dumps(error, ensure_ascii=False)
                    status = row.get('status') or 'unknown'
                    if status in {'rendered', 'reused', 'success', 'published'}:
                        status = 'published'
                    rows['object:' + key] = self.record('object:' + key, key,
                        row.get('name') or facts.get('name') or previous.get('name'), status, 'Build', str(error),
                        row.get('bbox') or facts.get('bbox') or previous.get('bbox'))
            for index, path in enumerate(self.report_paths):
                try:
                    if path.suffix.lower() == '.csv':
                        with path.open(encoding='utf-8-sig', newline='') as stream:
                            report_rows = list(csv.DictReader(stream))
                    else:
                        data = read_json(path)
                        report_rows = data if isinstance(data, list) else data.get('rows') if isinstance(data, dict) else None
                    if not isinstance(report_rows, list):
                        raise ValueError('Erwartet wird eine CSV-Prüftabelle oder JSON mit rows.')
                    for number, row in enumerate(report_rows):
                        if not isinstance(row, dict):
                            raise ValueError('Ungültige Prüfzeile')
                        key = identity(row.get('river_id') or row.get('qid') or row.get('wikidata_id'))
                        entry = entries.get(key, {})
                        record = self.record(f'report:{index}:{number}', key, row.get('name') or entry.get('name'),
                            row.get('status') or 'review',
                            (path.parent.name[:8] + '/' + path.name) if len(path.parent.name) == 32 else path.name, str(row.get('reason') or row.get('message') or ''),
                            row.get('bbox') or entry.get('bbox'))
                        record['details'] = row
                        rows[record['key']] = record
                except (OSError, ValueError, csv.Error) as exc:
                    warnings.append(f'{path.name}: {exc}')
            wanted = {r['identity'] for r in rows.values() if r['identity'] and not r['bbox']}
            if wanted and paths[2].is_file():
                try:
                    boxes = catalogue_boxes(paths[2], wanted)
                    for row in rows.values():
                        row['bbox'] = row['bbox'] or boxes.get(row['identity'])
                except (OSError, ValueError) as exc:
                    warnings.append(f'Katalog: {exc}')
            for row in rows.values():
                row['search'] = ' '.join(str(row.get(k) or '') for k in ('identity', 'name', 'reason', 'source', 'status')).casefold()
            self.entries, self.rows, self.warnings = entries, list(rows.values()), warnings
            self.stamp = stamp

    @staticmethod
    def record(key, ident, name, status, source, reason, bbox):
        return dict(key=key, identity=ident, name=str(name or ident or 'Ohne eindeutige Kennung'),
                    status=str(status), source=source, reason=reason, bbox=bounds(bbox))

    def filtered(self, query):
        self.reload()
        words = query.get('q', '').casefold().split()
        status, source = query.get('status', 'problems'), query.get('source', '')
        with self.lock:
            return [r for r in self.rows if (not source or r['source'] == source)
                    and (status == 'all' or (r['status'] in PROBLEMS if status == 'problems' else r['status'] == status))
                    and all(w in r['search'] for w in words)]

    def artifact(self, ident, kind):
        with self.lock:
            entry = self.entries.get(ident)
            if entry is None or kind not in {'river_json', 'svg', 'geojson'}:
                raise ValueError('Für dieses Objekt ist keine passende Datei vorhanden')
            return safe_file(self.site, entry.get('artifacts', {}).get(kind))

    def detail(self, key):
        self.reload()
        with self.lock:
            row = next((r for r in self.rows if r['key'] == key), None)
            if row is None:
                raise ValueError('Eintrag nicht gefunden')
            result = {k: v for k, v in row.items() if k != 'search'}
            entry = self.entries.get(row['identity'], {})
            result['entry'] = {k: entry.get(k) for k in ('entity_kind', 'length_km', 'osm_relation_ids', 'osm_way_ids')}
            result['artifacts'] = {}
            for kind in ('river_json', 'svg', 'geojson'):
                try:
                    self.artifact(row['identity'], kind)
                    result['artifacts'][kind] = f'/artifact/{row["identity"]}/{kind}'
                except ValueError:
                    pass
            return result
