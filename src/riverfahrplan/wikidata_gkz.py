"""Source-backed P3866 review/export. Never writes to Wikidata."""
import argparse
import csv
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import io
import json
from pathlib import Path
import re
import tempfile
import sys
import time
import unicodedata
from urllib.parse import urlencode, urlsplit

import requests

PROPERTY = 'P3866'
API = 'https://www.wikidata.org/w/api.php'
QUERY = 'https://query.wikidata.org/sparql'
NLWKN = 'https://www.umweltkarten-niedersachsen.de/arcgis/rest/services/Hydro_wms/MapServer/13'
QID = re.compile(r'Q[1-9][0-9]*')
GKZ = re.compile(r'[1-9][0-9]{0,12}')
FIELDS = ('river_id', 'name', 'wikidata_id', 'gkz', 'existing_values', 'status',
          'reason', 'osm_objects', 'official_name', 'source_url', 'source_retrieved', 'checked_at', 'code_owners')


def _retry_delay(response, attempt):
    raw = getattr(response, 'headers', {}).get('Retry-After')
    delay = 5 * (attempt + 1)
    if raw:
        try:
            requested = int(raw)
        except (TypeError, ValueError):
            try:
                requested = (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                requested = delay
        delay = max(delay, requested)
    # Never retry earlier than requested; long service pauses need a later run.
    if delay > 30:
        raise ValueError(f'Wikidata verlangt eine längere Pause (Retry-After: {raw}); Export später erneut starten')
    return delay


def _read_json(session, url, params):
    """At most three attempts for explicit temporary service rejections."""
    for attempt in range(3):
        response = session.get(url, params=params,
            headers={'User-Agent':'osm-river-fahrplan/0.1 (https://github.com/bitnapper/osm-river-fahrplan)'}, timeout=30)
        status = getattr(response, 'status_code', 200)
        headers = getattr(response, 'headers', {})
        # Do not repeat expensive queries after generic proxy/query timeouts.
        transient = status == 429 or (status == 503 and 'Retry-After' in headers)
        if not transient:
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError('Invalid Wikidata JSON response')
            error = data.get('error')
            transient = isinstance(error, dict) and error.get('code') in {'maxlag', 'ratelimited'}
            if not error:
                return data
            if not transient:
                raise ValueError(f'Wikidata query failed: {error}')
        if attempt == 2:
            raise ValueError('Wikidata ist nach drei Versuchen weiterhin ausgelastet; Export später erneut starten')
        delay = _retry_delay(response, attempt)
        print(f'Wikidata ausgelastet; neuer Versuch in {delay:g} Sekunden ({attempt + 2}/3) …', file=sys.stderr, flush=True)
        time.sleep(delay)


def _name(value):
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).casefold().split())


def _codes(records):
    values = set()
    for record in records:
        raw = record.get('tags', {}).get('ref:fgkz', '')
        if not isinstance(raw, str):
            values.add('<invalid>')
        else:
            values.update(v.strip() for v in raw.split(';') if v.strip())
    return sorted(values)


def _identities(records):
    return sorted({f"{r['object_type']}/{r['osm_id']}" for r in records
                   if r.get('object_type') in {'way', 'relation'} and isinstance(r.get('osm_id'), int)})


def _source_valid(source):
    try:
        target = urlsplit(source['url'])
        retrieved = date.fromisoformat(source['retrieved'])
        return bool(source.get('name') and source.get('license') and
                    target.scheme == 'https' and target.netloc and not target.username and
                    not target.password and source['retrieved'] == retrieved.isoformat() and retrieved <= date.today() and
                    not any(c in source['url'] for c in '\r\n|'))
    except (KeyError, TypeError, ValueError):
        return False


def build_candidates(collection, river, parent_code):
    """Require exact OSM code and the explicitly named official gwz value.

    NLWKN gkz is a basin identifier; only its explicit gwz field may supply
    P3866. A CLI-selected code, name match or spatial containment alone cannot.
    Other source schemas need a dedicated adapter before becoming confirmed.
    """
    source = collection.get('source', {})
    records = river.get('metadata', {}).get('osm_objects', [])
    main = [r for r in records if r.get('object_type') in {'way', 'relation'} and 'main' in r.get('roles', [])]
    targets = [(river.get('name'), river.get('wikidata_id'), main, parent_code)]
    for branch in river.get('branches', []):
        if branch.get('kind') != 'tributary':
            continue
        ways = set(branch.get('way_ids') or [branch.get('way_id')])
        related = [r for r in records if
                   (r.get('object_type') == 'way' and r.get('osm_id') in ways) or
                   (r.get('object_type') == 'relation' and r.get('osm_id') == branch.get('relation_id'))]
        targets.append((branch.get('label'), branch.get('wikidata_id'), related, None))
    candidates = []
    for name, qid, related, selected in targets:
        codes = _codes(related)
        proposed = selected or (codes[0] if len(codes) == 1 else '')
        # Conflicting identities on any exact member require review as well.
        identities = {v.strip() for r in related for v in str(r.get('tags', {}).get('wikidata', '')).split(';') if v.strip()}
        reason = ''
        if len(codes) != 1 or codes[0] != proposed or not GKZ.fullmatch(proposed):
            reason = 'missing_or_conflicting_osm_code'
        elif identities and identities != {qid}:
            reason = 'conflicting_osm_wikidata_identity'
        elif not _source_valid(source):
            reason = 'missing_source_or_retrieval_date'
        elif source.get('url') != NLWKN:
            reason = 'unsupported_official_source'
        official = [f.get('properties', {}) for f in collection.get('features', [])
                    if str(f.get('properties', {}).get('gkz', '')) == proposed]
        # gew_abschn is often null, even for explicitly identified rivers.
        # kennung describes the polygon; neither supplies the watercourse ID.
        # Keep the unique record even on a name mismatch for useful review.
        evidence = official[0] if len(official) == 1 else {}
        if not reason:
            if not official:
                reason = 'official_code_missing'
            elif len(official) != 1:
                reason = 'ambiguous_official_code'
            elif str(evidence.get('gwz', '')) != proposed:
                reason = 'official_watercourse_code_mismatch'
            elif not _name(name) or _name(evidence.get('gew_name')) != _name(name):
                reason = 'official_name_mismatch'
        object_id = evidence.get('objectid')
        if not reason and (not isinstance(object_id, int) or object_id <= 0):
            reason = 'missing_official_object_identity'
        url = ''
        if isinstance(object_id, int) and object_id > 0:
            url = NLWKN + '/query?' + urlencode({'f':'json', 'objectIds':str(object_id),
                                                'outFields':'*', 'returnGeometry':'false'})
        candidates.append({
            'name': name or '', 'wikidata_id': qid, 'gkz': proposed,
            'osm_codes': codes, 'osm_objects': _identities(related),
            'confirmation': 'confirmed' if not reason else 'review',
            'reason': reason or 'exact_osm_code_and_named_official_gwz',
            'official': {k:evidence.get(k) for k in ('objectid', 'gkz', 'gwz', 'gew_name', 'gew_abschn', 'kennung')},
            'source': {**source, 'record_url':url},
        })
    return candidates


def load_candidates(output):
    """Read only indexed, versioned imports; no stale unindexed exports."""
    output = Path(output)
    index = json.loads((output / 'catchments-index.json').read_text(encoding='utf-8'))
    if index.get('schema_version') != 1 or not isinstance(index.get('rivers'), dict):
        raise ValueError('Unsupported catchment index')
    rows = []
    for river_id, relative in sorted(index['rivers'].items()):
        if not re.fullmatch(r'[QRW][1-9][0-9]*', river_id):
            raise ValueError('Invalid river identity in catchment index')
        if not isinstance(relative, str) or not re.fullmatch(re.escape(f'catchments/{river_id}-') + r'[a-f0-9]{16}\.geojson', relative):
            raise ValueError('Invalid catchment path in index')
        path = output / relative
        if not path.resolve().is_relative_to(output.resolve()):
            raise ValueError('Catchment path escapes output directory')
        data = json.loads(path.read_text(encoding='utf-8'))
        candidates = data.get('gkz_candidates')
        if candidates is None:
            rows.append({'river_id':river_id, 'name':'', 'wikidata_id':river_id if QID.fullmatch(river_id) else None,
                         'gkz':data.get('gkz', ''), 'confirmation':'review', 'reason':'legacy_import_requires_reimport'})
        elif not isinstance(candidates, list):
            raise ValueError('Invalid GKZ candidate list')
        else:
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    raise ValueError('Invalid GKZ candidate')
                rows.append({**candidate, 'river_id':river_id})
    return rows


def fetch_entities(qids, session=None, maxlag=None):
    """Read all claims in bounded batches. An incomplete response is an error."""
    session = session or requests.Session()
    entities = {}
    ids = sorted(set(qids))
    if any(not QID.fullmatch(qid) for qid in ids):
        raise ValueError('Invalid Wikidata identity')
    if maxlag is not None and (not isinstance(maxlag, int) or maxlag < 0):
        raise ValueError('maxlag must be a nonnegative integer')
    for offset in range(0, len(ids), 50):
        batch = ids[offset:offset + 50]
        params = {'action':'wbgetentities', 'ids':'|'.join(batch),
                  'props':'claims', 'format':'json', 'redirects':'no'}
        if maxlag is not None:
            params['maxlag'] = maxlag
        data = _read_json(session, API, params)
        if data.get('error') or not isinstance(data.get('entities'), dict):
            raise ValueError(f'Wikidata query failed: {data.get("error", "missing entities")}')
        for qid in batch:
            entity = data['entities'].get(qid)
            if not isinstance(entity, dict):
                raise ValueError(f'Incomplete Wikidata response for {qid}')
            entities[qid] = entity
    return entities


def _confirmed(candidate):
    """Recheck stored evidence rather than trusting a confirmation flag."""
    code = candidate.get('gkz')
    evidence = candidate.get('official', {})
    source = candidate.get('source', {})
    if not isinstance(evidence, dict) or not isinstance(source, dict):
        return False
    object_id = evidence.get('objectid')
    expected_url = NLWKN + '/query?' + urlencode({'f':'json', 'objectIds':str(object_id),
                                                  'outFields':'*', 'returnGeometry':'false'})
    return bool(isinstance(code, str) and GKZ.fullmatch(code) and
                candidate.get('confirmation') == 'confirmed' and candidate.get('osm_codes') == [code] and
                candidate.get('osm_objects') and all(re.fullmatch(r'(way|relation)/[1-9][0-9]*', key)
                                                       for key in candidate['osm_objects']) and
                evidence.get('gkz') == code and evidence.get('gwz') == code and
                isinstance(object_id, int) and object_id > 0 and
                _name(evidence.get('gew_name')) == _name(candidate.get('name')) and _name(candidate.get('name')) and
                _source_valid(source) and source.get('url') == NLWKN and source.get('record_url') == expected_url)


def fetch_code_owners(codes, session=None):
    """P3866 is distinct-valued: also check assignments on other items."""
    session = session or requests.Session()
    result = {}
    codes = sorted(set(codes))
    if any(not isinstance(code, str) or not GKZ.fullmatch(code) for code in codes):
        raise ValueError('Invalid LAWA code')
    for offset in range(0, len(codes), 50):
        batch = codes[offset:offset + 50]
        query = ('SELECT DISTINCT ?item ?code WHERE { VALUES ?code { ' +
                 ' '.join(json.dumps(code) for code in batch) +
                 ' } ?item <http://www.wikidata.org/prop/P3866>/<http://www.wikidata.org/prop/statement/P3866> ?code . }')
        data = _read_json(session, QUERY, {'query':query, 'format':'json'})
        bindings = data.get('results', {}).get('bindings')
        if not isinstance(bindings, list):
            raise ValueError('Incomplete Wikidata code ownership response')
        for binding in bindings:
            code = binding.get('code', {}).get('value')
            item = binding.get('item', {}).get('value', '')
            if code not in batch or not re.fullmatch(r'http://www.wikidata.org/entity/Q[1-9][0-9]*', item):
                raise ValueError('Invalid Wikidata code ownership binding')
            result.setdefault(code, set()).add(item.rsplit('/', 1)[1])
    return result


def review_candidates(candidates, entities, owners, checked_at=None):
    checked_at = checked_at or date.today().isoformat()
    # Aggregate conflicts across imports before considering any statement.
    by_qid, by_code = {}, {}
    for c in candidates:
        qid, code = c.get('wikidata_id'), c.get('gkz')
        if isinstance(qid, str) and QID.fullmatch(qid) and code:
            by_qid.setdefault(qid, set()).add(code)
            by_code.setdefault(code, set()).add(qid)
    rows, lines, emitted = [], [], set()
    for c in candidates:
        qid, code = c.get('wikidata_id'), c.get('gkz', '')
        row = {'river_id':c['river_id'], 'name':c.get('name', ''), 'wikidata_id':qid or '', 'gkz':code,
               'existing_values':'', 'status':'review', 'reason':c.get('reason', ''),
               'osm_objects':';'.join(c.get('osm_objects', [])),
               'official_name':c.get('official', {}).get('gew_name') or '',
               'source_url':c.get('source', {}).get('record_url') or c.get('source', {}).get('url', ''),
               'source_retrieved':c.get('source', {}).get('retrieved', ''), 'checked_at':checked_at,
               'code_owners':';'.join(sorted(owners.get(code, set())))}
        if not isinstance(qid, str) or not QID.fullmatch(qid):
            row.update(status='no_wikidata', reason='no_valid_wikidata_identity')
        elif len(by_qid.get(qid, set())) > 1 or len(by_code.get(code, set())) > 1:
            row.update(status='conflict', reason='conflicting_import_assignments')
        elif owners.get(code, set()) - {qid}:
            row.update(status='conflict', reason='code_already_assigned_to_other_wikidata_item')
        elif not _confirmed(c):
            row.update(reason=c.get('reason') if c.get('confirmation') == 'review' else 'unconfirmed_evidence')
        else:
            entity = entities.get(qid)
            if not isinstance(entity, dict) or 'claims' not in entity or entity.get('id') != qid or 'missing' in entity or 'redirect' in entity:
                row.update(status='unavailable', reason='missing_redirected_or_incomplete_entity')
            else:
                if not isinstance(entity['claims'], dict):
                    raise ValueError(f'Invalid Wikidata claims for {qid}')
                claims = entity['claims'].get(PROPERTY, [])
                if not isinstance(claims, list):
                    raise ValueError(f'Invalid P3866 statements for {qid}')
                values = [s.get('mainsnak', {}).get('datavalue', {}).get('value') for s in claims]
                row['existing_values'] = ';'.join(str(v) if v is not None else '<unknown/no value>' for v in values)
                if claims:
                    if all(v == code and s.get('rank') != 'deprecated' and
                           s.get('mainsnak', {}).get('snaktype') == 'value' for s, v in zip(claims, values)):
                        row.update(status='existing', reason='same_value_already_present')
                    else:
                        row.update(status='conflict', reason='existing_different_unknown_or_deprecated_statement')
                elif (qid, code) in emitted:
                    row.update(status='duplicate', reason='already_exported_from_another_import')
                else:
                    row.update(status='ready', reason='confirmed_missing')
                    source = c['source']
                    line = '|'.join([qid, PROPERTY, json.dumps(code), 'S854', json.dumps(source['record_url']),
                                     'S813', f"+{source['retrieved']}T00:00:00Z/11"])
                    lines.append(line)
                    emitted.add((qid, code))
        rows.append(row)
    return rows, '\n'.join(lines) + ('\n' if lines else '')


def review_csv(rows):
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    for row in rows:
        # Prevent spreadsheet formula evaluation of externally supplied names.
        safe = {k:("'" + str(v) if str(v).lstrip().startswith(('=', '+', '-', '@')) else v) for k, v in row.items()}
        writer.writerow(safe)
    return buffer.getvalue()


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='Fehlende LAWA-Kennzahlen als CSV und QuickStatements prüfen; keine Wikidata-Schreibzugriffe')
    parser.add_argument('--output', type=Path, required=True, help='Buildordner mit importierten Einzugsgebieten')
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--quickstatements', type=Path, required=True)
    parser.add_argument('--maxlag', type=int, help='für unbeaufsichtigte Läufe empfohlen: --maxlag 5; interaktiv ohne Lag-Sperre')
    args = parser.parse_args()
    try:
        destinations = [args.review.resolve(), args.quickstatements.resolve()]
        if destinations[0] == destinations[1] or any(p.is_relative_to(args.output.resolve()) for p in destinations):
            raise ValueError('Exportdateien müssen verschieden sein und außerhalb des Buildordners liegen')
        candidates = load_candidates(args.output)
        ids = {c['wikidata_id'] for c in candidates if isinstance(c.get('wikidata_id'), str) and QID.fullmatch(c['wikidata_id'])}
        entities = fetch_entities(ids, maxlag=args.maxlag) if args.maxlag is not None else fetch_entities(ids)
        owners = fetch_code_owners({c['gkz'] for c in candidates if _confirmed(c)})
        rows, statements = review_candidates(candidates, entities, owners)
        _write(args.review, review_csv(rows))
        _write(args.quickstatements, statements)
        counts = {status:sum(r['status'] == status for r in rows) for status in sorted({r['status'] for r in rows})}
        print('GKZ-Prüfung: ' + ', '.join(f'{k}={v}' for k, v in counts.items()))
        print(f'Prüftabelle: {args.review.resolve()}')
        print(f'QuickStatements: {args.quickstatements.resolve()} ({len(statements.splitlines())} Ergänzungen; keine Wikidata-Schreibzugriffe)')
    except (OSError, ValueError, TypeError, KeyError, requests.RequestException) as error:
        parser.exit(1, f'Fehler: {error}\n')


if __name__ == '__main__':
    main()
