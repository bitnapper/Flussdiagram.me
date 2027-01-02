"""Read-only build/report catalogue for the local administration console."""
import csv
import json
import math
from pathlib import Path
import re
import tempfile
import threading
import zlib

from .detail_io import read_json as read_json
from .admin_qa import QaIndex, report_items

IDENTITY = re.compile(r'[QRW][1-9][0-9]*\Z')
PROBLEMS = {'error', 'deferred', 'review_required', 'review', 'conflict', 'unavailable', 'warning'}


WIKIDATA_PROPERTY_LABELS = {
    'P200': 'Zufluss',
    'P201': 'Abfluss',
    'P248': 'angegeben in',
    'P402': 'OpenStreetMap-Relations-ID',
    'P403': 'Mündung',
    'P625': 'Koordinaten',
    'P813': 'Abrufdatum',
    'P854': 'Quellen-URL',
    'P885': 'Quelle des Gewässers',
    'P974': 'Nebenfluss',
    'P2044': 'Höhe über dem Meeresspiegel',
    'P2148': 'Entfernung von der Mündung',
    'P3866': 'LAWA-Gewässerkennzahl',
    'P3871': 'Orografische Seite',
    'P4614': 'Einzugsgebiet',
    'P7227': 'DIBAVOD-ID',
    'P10689': 'OpenStreetMap-Weg-ID',
    'P11693': 'OpenStreetMap-Knoten-ID',
}
PROPERTY_MENTION = re.compile(r'https?://[^\s]+|(?<![\w(])P[1-9][0-9]*\b')


def label_property_mentions(message):
    def label(match):
        property_id = match.group()
        name = WIKIDATA_PROPERTY_LABELS.get(property_id)
        return f'{name} ({property_id})' if name else property_id

    return PROPERTY_MENTION.sub(label, message)


CATCHMENT_REASONS = {
    'invalid_osm_code': 'Ungültige OSM-Kennzahl',
    'official_name_mismatch': 'Name weicht vom amtlichen Bestand ab',
    'no_exact_official_watercourse_record': 'Kennzahl fehlt im amtlichen Bestand',
    'multiple_build_rivers_for_one_code': 'Kennzahl mehrfach zugeordnet',
    'conflicting_osm_wikidata_identity': 'Widersprüchliche Wikidata-IDs in OSM',
    'missing_or_conflicting_osm_code': 'Widersprüchliche OSM-Kennzahlen',
}


def catchment_findings(data):
    if (not isinstance(data, dict) or data.get('schema_version') != 1
            or not isinstance(data.get('rivers'), list)):
        raise ValueError('Ungültiger Einzugsgebietsbericht')
    for row in data['rivers']:
        if not isinstance(row, dict):
            raise ValueError('Ungültige Einzugsgebiets-Prüfzeile')
        status, reason = row.get('status'), row.get('reason')
        codes = row.get('original_osm_codes') or []
        if status in {'imported', 'reused', 'confirmed'}:
            if not any(code.startswith('DE:') for code in codes):
                continue
            yield row, 'warning', 'OSM-Präfix beim Abgleich berücksichtigt'
        elif status == 'error':
            message = str(reason or '').casefold()
            if 'overlap' in message:
                category = 'Überlappende Teilflächen'
            elif 'geometry' in message or 'polygon' in message or 'overlay' in message:
                category = 'Geometriefehler'
            elif 'tributary catchment code' in message:
                category = 'Mehrdeutige Zuflusskennzahl'
            else:
                category = 'Sonstiger Importfehler'
            yield row, 'error', category
        elif row.get('spatial_review', {}).get('status') == 'candidate':
            yield row, 'review', 'Räumlicher Prüfvorschlag (amtlicher Name fehlt)'
        elif row.get('spatial_review', {}).get('status') == 'far_from_basin':
            yield row, 'review', 'Mündung weit vom amtlichen Gebiet entfernt'
        elif reason in CATCHMENT_REASONS:
            # The common absence of an OSM code is coverage information.
            if reason == 'missing_or_conflicting_osm_code' and len(codes) < 2:
                continue
            yield row, 'review', CATCHMENT_REASONS[reason]


def report_source(path):
    parent = path.parent.name
    if re.fullmatch(r'[0-9a-f]{32}|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[.][0-9]{6}Z', parent):
        return f'{parent}/{path.name}'
    return path.name


def identity(value):
    return value if isinstance(value, str) and IDENTITY.fullmatch(value) else None


def entry_key(record):
    """Keep a watercourse and waterbody sharing an OSM identity distinct."""
    ident = identity(record.get('river_id') or record.get('wikidata_id'))
    if ident and record.get('entity_kind') == 'waterbody':
        return 'waterbody:' + ident
    return ident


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


def osm_ids(*records, ident=None):
    """Only explicit, positive OSM identities; never derive an OSM ID from a QID."""
    result = {}
    for kind in ('node', 'way', 'relation'):
        key = f'osm_{kind}_ids'
        values = set()
        for record in records:
            if not isinstance(record, dict):
                continue
            candidates = record.get(key, [])
            if isinstance(candidates, str):
                try:
                    candidates = json.loads(candidates)
                except ValueError:
                    candidates = []
            if isinstance(candidates, list):
                values.update(v for v in candidates if type(v) is int and 0 < v <= 2**53 - 1)
            objects = record.get('osm_objects', [])
            if isinstance(objects, str):
                objects = objects.split(';')
            if isinstance(objects, list):
                for obj in objects:
                    match = re.fullmatch(r'(node|way|relation)/([1-9][0-9]*)', obj) if isinstance(obj, str) else None
                    if match and match[1] == kind and int(match[2]) <= 2**53 - 1:
                        values.add(int(match[2]))
            connection = record.get('osm')
            if isinstance(connection, dict):
                object_id = connection.get('osm_id')
                if connection.get('object_type') == kind and type(object_id) is int and 0 < object_id <= 2**53 - 1:
                    values.add(object_id)
                candidates = (connection.get('way_ids') if kind == 'way' else
                              [connection.get('confluence_node_id')] if kind == 'node' else [])
                if isinstance(candidates, list):
                    values.update(v for v in candidates if type(v) is int and 0 < v <= 2**53 - 1)
            for singular in (f'osm_{kind}_id', f'{kind}_id'):
                value = record.get(singular)
                if type(value) is int and 0 < value <= 2**53 - 1:
                    values.add(value)
        if identity(ident) and ident.startswith({'relation': 'R', 'way': 'W'}.get(kind, '!')):
            value = int(ident[1:])
            if value <= 2**53 - 1:
                values.add(value)
        result[key] = sorted(values)
    return result


def catalogue_records(path, wanted):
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
                    key_id = entry_key({**properties, 'river_id': properties.get('river_id')
                                        or properties.get('wikidata_id') or feature.get('id')})
                    if key_id in wanted:
                        previous = found.get(key_id, {})
                        found[key_id] = dict(
                            name=properties.get('name') or previous.get('name'),
                            bbox=bounds(feature.get('bbox')) or previous.get('bbox'),
                            **osm_ids(previous, properties))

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


def catalogue_boxes(path, wanted):
    return {key: record['bbox'] for key, record in catalogue_records(path, wanted).items()
            if record['bbox']}


class ReportDetails:
    """Compressed, anonymous detail records for one snapshot, under AdminProject.lock."""

    def __init__(self):
        self.file = None

    def append(self, row):
        if self.file is None:
            self.file = tempfile.TemporaryFile()
        offset = self.file.tell()
        data = zlib.compress(json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode(), 1)
        self.file.write(len(data).to_bytes(8, 'little'))
        self.file.write(data)
        return offset

    def read(self, offset):
        self.file.seek(offset)
        length = int.from_bytes(self.file.read(8), 'little')
        return json.loads(zlib.decompress(self.file.read(length)))

    def close(self):
        if self.file is not None:
            self.file.close()


def needs_review(row):
    counts = row.get('qa_counts')
    return row['status'] in PROBLEMS or bool(counts and (counts.get('error') or counts.get('warning')))


class AdminProject:
    def __init__(self, output, reports=(), *, allow_missing=False):
        self.root = Path(output).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError('Build-Ausgabe muss ein Verzeichnis sein')
        self.allow_missing = allow_missing
        self.site = self.root / 'site' if (self.root / 'site/manifest.json').is_file() else self.root
        if not allow_missing and not (self.site / 'manifest.json').is_file():
            raise ValueError('Kein Build mit manifest.json gefunden')
        self.report_paths = [Path(p).resolve(strict=True) for p in reports]
        self.lock = threading.RLock()
        self.entries, self.rows, self.warnings = {}, [], []
        self.qa_state = None
        self.qa = QaIndex()
        self.details = ReportDetails()
        self.publications = {}
        self.stamp = None
        self.reload()

    def add_report(self, path):
        with self.lock:
            if path not in self.report_paths:
                self.report_paths.append(path)
            self.stamp = None

    def reload(self):
        with self.lock:
            if self.allow_missing:
                self.site = self.root / 'site' if (self.root / 'site/manifest.json').is_file() else self.root
                if not (self.site / 'manifest.json').exists():
                    if self.stamp is not None or not self.qa.valid:
                        self.qa.close()
                        self.qa = QaIndex()
                        if self.qa_state:
                            self.qa.restore(self.qa_state)
                    self.details.close()
                    self.publications = {}
                    self.entries, self.rows = {}, []
                    self.warnings = ['Noch kein vollständiges Manifest vorhanden. Build starten oder Auftragsprotokoll prüfen.']
                    self.stamp = None
                    return
            paths = [self.site / 'manifest.json', self.root / 'build-report.json',
                     self.site / 'catalogue.geojson', self.site / 'catchments-report.json', *self.report_paths]
            stamp = []
            for path in paths:
                if path.is_file():
                    info = path.stat()
                    stamp.append((str(path), info.st_ino, info.st_mtime_ns, info.st_size))
                else:
                    stamp.append((str(path), None))
            if stamp == self.stamp and self.qa.valid:
                return
            entries, rows, warnings = {}, {}, []
            for number, (_, entry) in enumerate(report_items(paths[0], manifest=True), 1):
                if not isinstance(entry, dict) or not isinstance(entry.get('artifacts', {}), dict):
                    raise ValueError('Ungültiger Manifest-Eintrag')
                ident = identity(entry.get('river_id') or entry.get('wikidata_id'))
                key = entry_key(entry)
                if key is None:
                    raise ValueError(f'Ungültige oder fehlende Gewässerkennung im Manifest, Eintrag {number}: '
                                     f'{str(entry.get("river_id") or entry.get("wikidata_id"))[:120]!r}')
                if key in entries:
                    raise ValueError(f'Manifest enthält doppelte Gewässerkennung: {key} (Eintrag {number})')
                # Keep only fields used by the console and publication checks.
                entries[key] = {k: entry[k] for k in (
                    'name', 'entity_kind', 'artifacts', 'length_km', 'bbox', 'osm_relation_ids',
                    'osm_way_ids', 'osm_node_ids') if k in entry}
                rows['object:' + key] = self.record('object:' + key, ident, entry.get('name'), 'published', 'Build', '',
                    entry.get('bbox'), entry_id=key, entity_kind=entry.get('entity_kind') or 'river', osm=entry)
            qa = QaIndex(stamp[1])
            details = ReportDetails()
            publications = {}
            if paths[1].is_file():
                for section, row in report_items(paths[1]):
                    if section == 'update':
                        if isinstance(row.get('preview_job'), str) and row.get('published'):
                            publications[row['preview_job']] = row['published']
                        continue
                    if section == 'completed':
                        if not row:
                            warnings.append('Der letzte Build wurde nicht vollständig abgeschlossen.')
                        continue
                    if section == 'structure':
                        ident = identity(row.get('wikidata_id'))
                        key = ident
                        waterbody = 'waterbody:' + str(ident)
                        if waterbody in entries and (ident not in entries or row.get('code') == 'missing_water_type'):
                            key = waterbody
                        qa.add(row, 'structure', ident, entries.get(key, {}).get('name'), key)
                        continue
                    ident = identity(row.get('river_id') or row.get('wikidata_id'))
                    key = entry_key(row)
                    if not key:
                        continue
                    facts = row.get('facts') or {}
                    previous = rows.get('object:' + key, {})
                    model_qa = row.get('qa') or {}
                    if not isinstance(model_qa, dict) or not isinstance(model_qa.get('findings', []), list):
                        raise ValueError('Ungültige QA-Befunde im Build-Bericht')
                    for finding in model_qa.get('findings', []):
                        # The connectivity check covers the whole main course, which
                        # can span several OSM relations under one Wikidata ID.
                        if (isinstance(finding, dict) and finding.get('code') == 'disconnected_main_relation'
                                and not finding.get('osm_id') and not finding.get('details')):
                            relations = entries.get(key, {}).get('osm_relation_ids')
                            if isinstance(relations, list) and relations:
                                finding = dict(finding, details={'relation_ids': relations})
                        qa.add(finding, 'model', ident, row.get('name') or facts.get('name') or previous.get('name'), key)
                    error = row.get('error') or row.get('message') or row.get('reason') or ''
                    category = error.get('category') if isinstance(error, dict) else None
                    if isinstance(error, dict):
                        error = error.get('message') or json.dumps(error, ensure_ascii=False)
                    status = row.get('status') or 'unknown'
                    if status in {'rendered', 'reused', 'success', 'published'}:
                        status = 'published'
                    rows['object:' + key] = self.record('object:' + key, ident,
                        row.get('name') or facts.get('name') or previous.get('name'), status, 'Build', str(error),
                        row.get('bbox') or facts.get('bbox') or previous.get('bbox'), entry_id=key,
                        entity_kind=previous.get('entity_kind') or row.get('entity_kind') or 'river',
                        category=category, osm=osm_ids(previous.get('osm'), row, facts, ident=ident))
                    if status in PROBLEMS or row.get('diagnostics'):
                        rows['object:' + key]['details'] = details.append(row)
                        if row.get('osm'):
                            rows['object:' + key]['explicit_osm'] = any(osm_ids({'osm': row['osm']}).values())
            if paths[3].is_file():
                try:
                    for number, (row, status, category) in enumerate(catchment_findings(read_json(paths[3]))):
                        ident = identity(row.get('river_id'))
                        if not ident:
                            continue
                        entry = entries.get(ident, {})
                        reason = row.get('explanation') or row.get('reason') or category
                        codes = row.get('original_osm_codes') or ([row['gkz']] if row.get('gkz') else [])
                        if codes:
                            reason += ' OSM-Kennzahl: ' + ', '.join(codes) + '.'
                        if row.get('official_name') and row['official_name'] not in reason:
                            reason += ' Amtlicher Name: ' + row['official_name'] + '.'
                        evidence = row.get('spatial_review', {})
                        if evidence.get('status') in {'candidate', 'far_from_basin'}:
                            reason += (f' Mündung zum Gebiet: {evidence["mouth_distance_m"]:g} m, '
                                       f'zum Gebietsrand: {evidence["boundary_distance_m"]:g} m. '
                                       f'Hauptlauf im Gebiet: {evidence["course_inside_percent"]:g} %, '
                                       f'Mündungsabschnitt: {evidence["terminal_inside_percent"]:g} %.')
                        key = f'catchment:{number}:{ident}'
                        record = self.record(key, ident, row.get('name') or entry.get('name'), status,
                            'Einzugsgebiete · ' + category, reason, entry.get('bbox'),
                            entity_kind='river', osm=entries.get(ident))
                        record['details'] = row
                        rows[key] = record
                except (OSError, ValueError, TypeError) as exc:
                    warnings.append(f'{paths[3].name}: {exc}')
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
                        reference = entry_key({**row, 'river_id': key})
                        if key and reference == key and key not in entries and row.get('entity_kind') is None:
                            reference = 'waterbody:' + key if 'waterbody:' + key in entries else key
                        entry = entries.get(reference, {})
                        connection_osm = osm_ids({'osm': row.get('osm')})
                        record = self.record(f'report:{index}:{number}', key, row.get('name') or entry.get('name'),
                            row.get('status') or 'review',
                            report_source(path), ' '.join(str(v) for v in (row.get('explanation'), row.get('action')) if v)
                            or str(row.get('reason') or row.get('message') or ''),
                            row.get('bbox') or entry.get('bbox'), entry_id=reference,
                            entity_kind=entry.get('entity_kind') or ('river' if entry else row.get('entity_kind')),
                            osm=osm_ids(entry, rows.get('object:' + str(reference), {}).get('osm'), row, row.get('facts'), ident=key))
                        if any(connection_osm.values()):
                            record['osm'] = connection_osm
                        record['details'] = row
                        rows[record['key']] = record
                except (OSError, ValueError, csv.Error) as exc:
                    warnings.append(f'{path.name}: {exc}')
            wanted = {r['entry_id'] for r in rows.values() if r['entry_id']
                      and (r['status'] in PROBLEMS or not r['bbox'] or not any(r['osm'].values()))}
            if wanted and paths[2].is_file():
                try:
                    catalogue = catalogue_records(paths[2], wanted)
                    for row in rows.values():
                        found = catalogue.get(row['entry_id'], {})
                        row['bbox'] = row['bbox'] or found.get('bbox')
                        data = row.get('details')
                        if not (row.get('explicit_osm') or (isinstance(data, dict) and
                                any(osm_ids({'osm': data.get('osm')}).values()))):
                            row['osm'] = osm_ids(row['osm'], found, ident=row['identity'])
                        if row['name'] == row['identity'] and found.get('name'):
                            row['name'] = str(found['name'])
                except (OSError, ValueError) as exc:
                    warnings.append(f'Katalog: {exc}')
            for row in rows.values():
                row.pop('explicit_osm', None)
                # Reuse normalized ID lists if the report added no new objects.
                entry = entries.get(row['entry_id'])
                if entry:
                    for field, ids in row['osm'].items():
                        if ids and entry.get(field) == ids and all(type(v) is int for v in entry[field]):
                            row['osm'][field] = entry[field]
                row['search'] = ' '.join(str(row.get(k) or '') for k in ('identity', 'name', 'reason', 'technical_reason', 'source', 'status', 'entity_kind')).casefold()
            qa.bind_objects(rows)
            qa.finish()
            if self.qa_state:
                qa.restore(self.qa_state)
            self.details.close()
            self.details, self.publications = details, publications
            self.entries, self.rows, self.warnings = entries, list(rows.values()), warnings
            self.qa.close()
            self.qa = qa
            self.stamp = stamp

    def set_qa_state(self, path):
        with self.lock:
            if self.qa_state == path:
                return
            if self.qa_state is None:
                self.qa.restore(path)
                self.qa_state = path
            else:
                self.qa_state = path
                self.stamp = None
                self.reload()

    def qa_change(self, action, revision, ident, note=''):
        with self.lock:
            self.reload()
            if revision != self.qa.revision:
                return False
            self.qa.change(self.qa_state, action, ident, note)
            return True

    def qa_page(self, query):
        with self.lock:
            self.reload()
            return self.qa.page(query)

    @staticmethod
    def record(key, ident, name, status, source, reason, bbox, *, entry_id=None, entity_kind=None, osm=None, category=None):
        technical_reason = reason
        explanation = None
        if category == 'incomplete_extract':
            reason = 'Unvollständiger Datenausschnitt'
            explanation = ('Für den Hauptlauf fehlen Ways oder Knoten. Bitte die Abdeckung der '
                           'PBF-Dateien und die Verweise auf die OSM-Objekte prüfen.')
        elif category == 'unsupported_waterway':
            reason = 'Nicht unterstützter Gewässertyp'
            explanation = ('Die ausgewählten Ways sind vorhanden. Für keinen davon lässt sich '
                           'ein unterstützter Gewässertyp aus den Ways oder der Relation ableiten.')
        elif reason.strip().rstrip('.') == 'No main-river edges were found':
            reason = 'Kein nutzbarer Hauptlauf gefunden'
            explanation = ('In den geladenen Daten wurde für dieses Gewässer kein nutzbarer Linienabschnitt '
                           'des Hauptlaufs gefunden. Bitte die OSM-Ways, ihre Rollen in der Relation und '
                           'die Vollständigkeit der Ways und Knoten im verwendeten PBF prüfen. '
                           'Die Meldung allein belegt noch keinen OSM-Datenfehler.')
        return dict(key=key, identity=ident, name=str(name or ident or 'Ohne eindeutige Kennung'),
                    status=str(status), source=source, reason=label_property_mentions(reason), bbox=bounds(bbox),
                    technical_reason=technical_reason, explanation=explanation,
                    entry_id=entry_id or ident, entity_kind=entity_kind, osm=osm_ids(osm, ident=ident))

    def filtered(self, query):
        return list(self.iter_filtered(query))

    def iter_filtered(self, query):
        # Reload swaps the whole list. Hold its reference, not the lock,
        # while the caller scans a consistent snapshot.
        self.reload()
        words = query.get('q', '').casefold().split()
        status, source = query.get('status', 'problems'), query.get('source', '')
        with self.lock:
            rows = self.rows
        selected = query.get('key')

        def matches(row):
            if selected and row['key'] != selected:
                return False
            if status == 'problems':
                return needs_review(row)
            if status == 'qa':
                return bool(row.get('qa_counts'))
            if status in ('qa_error', 'qa_warning', 'qa_info'):
                return bool(row.get('qa_counts', {}).get(status[3:]))
            return status == 'all' or row['status'] == status

        return (r for r in rows if (not source or r['source'] == source)
                and matches(r)
                and all(w in r['search'] for w in words))

    def artifact(self, ident, kind):
        with self.lock:
            entry = self.entries.get(ident)
            if entry is None or kind not in {'river_json', 'svg', 'geojson'}:
                raise ValueError('Für dieses Objekt ist keine passende Datei vorhanden')
            artifacts = entry.get('artifacts', {})
            if kind == 'geojson' and artifacts.get('browser_diagram'):
                kind = 'river_json'
            return safe_file(self.site, artifacts.get(kind))

    def detail(self, key):
        self.reload()
        with self.lock:
            row = next((r for r in self.rows if r['key'] == key), None)
            if row is None:
                raise ValueError('Eintrag nicht gefunden')
            result = {k: v for k, v in row.items() if k != 'search'}
            if type(result.get('details')) is int:
                result['details'] = self.details.read(result['details'])
            entry = self.entries.get(row['entry_id'], {})
            result['entry'] = {k: entry.get(k) for k in ('entity_kind', 'length_km')}
            result['entry'].update(row['osm'])
            result['artifacts'] = {}
            for kind in ('river_json', 'svg', 'geojson'):
                try:
                    self.artifact(row['entry_id'], kind)
                    result['artifacts'][kind] = f'/artifact/{row["entry_id"]}/{kind}'
                except ValueError:
                    pass
            return result
