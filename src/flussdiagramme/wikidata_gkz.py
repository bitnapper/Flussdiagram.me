"""Source-backed P3866 review/export. Never writes to Wikidata."""
import argparse
import csv
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import io
import html
import json
from pathlib import Path
import re
import tempfile
import sys
import time
import unicodedata
from urllib.parse import urlencode, urlsplit

import requests

from .detail_io import detail_path, read_json
from .wikidata_export_paths import export_site
from .wikidata_redirects import canonical, osm_replacements

PROPERTY = 'P3866'
API = 'https://www.wikidata.org/w/api.php'
QUERY = 'https://query-next.wikidata.org/sparql'
NLWKN = 'https://www.umweltkarten-niedersachsen.de/arcgis/rest/services/Hydro_wms/MapServer/13'
QID = re.compile(r'Q[1-9][0-9]*')
GKZ = re.compile(r'[1-9][0-9]{0,12}')
FIELDS = ('river_id', 'name', 'wikidata_id', 'gkz', 'existing_values', 'status',
          'reason', 'osm_objects', 'official_name', 'source_url', 'source_retrieved', 'checked_at', 'code_owners',
          'explanation', 'action', 'code_owner_details', 'conflict_categories', 'priority', 'diagnostic_details',
          'osm_codes', 'official_gkz', 'official_gwz', 'official_section', 'official_object_id',
          'active_values', 'wikidata_values_available', 'canonical_wikidata_id',
          'wikidata_redirects', 'osm_replacements')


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
            headers={'User-Agent':'flussdiagramme/0.1 (https://github.com/bitnapper/Flussdiagram.me)'}, timeout=30)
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


def _wikidata_ids(records):
    return {value.strip() for record in records
            for value in str(record.get('tags', {}).get('wikidata', '')).split(';') if value.strip()}


def _resolve_missing_identity(qid, identities):
    """Only an unambiguous exact OSM tag can fill an absent model identity."""
    if qid in (None, '') and len(identities) == 1:
        value = next(iter(identities))
        if QID.fullmatch(value):
            return value
    return qid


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
        identities = _wikidata_ids(related)
        qid = _resolve_missing_identity(qid, identities)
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
            'osm_wikidata_ids': sorted(identities),
            'osm_wikidata_tags': [dict(object_type=r['object_type'], osm_id=r['osm_id'], value=r['tags']['wikidata'])
                                  for r in related if isinstance(r.get('tags', {}).get('wikidata'), str)],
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


def enrich_osm_tags(candidates, output):
    """Recover exact tag provenance for older imports; never match objects by name."""
    output = Path(output).resolve()
    grouped = {}
    for candidate in candidates:
        grouped.setdefault(candidate['river_id'], []).append(candidate)
    for river_id, rows in grouped.items():
        path = detail_path(output / 'rivers' / river_id / 'river.json').resolve()
        if not path.is_relative_to(output) or not path.is_file():
            continue
        model = read_json(path)
        objects = model.get('metadata', {}).get('osm_objects', [])
        for row in rows:
            selected = set(row.get('osm_objects', []))
            exact = [r for r in objects if f'{r.get("object_type")}/{r.get("osm_id")}' in selected]
            records = [r for r in exact if isinstance(r.get('tags', {}).get('wikidata'), str)]
            if records:
                row['osm_wikidata_tags'] = [dict(object_type=r['object_type'], osm_id=r['osm_id'], value=r['tags']['wikidata']) for r in records]
                identities = _wikidata_ids(records)
                row['osm_wikidata_ids'] = sorted(identities)
                qid = _resolve_missing_identity(row.get('wikidata_id'), identities)
                if qid and not row.get('wikidata_id'):
                    row['wikidata_id'] = qid
                    # Recovering a QID must not make stale code evidence exportable.
                    if set(_identities(exact)) != selected or _codes(exact) != row.get('osm_codes'):
                        row.update(confirmation='review', reason='missing_or_conflicting_osm_code')
                    elif row.get('reason') == 'conflicting_osm_wikidata_identity':
                        checked = {**row, 'confirmation': 'confirmed'}
                        if _confirmed(checked):
                            row.update(confirmation='confirmed', reason='exact_osm_code_and_named_official_gwz')
    return candidates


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
                  'props':'claims|labels|descriptions', 'languages':'de|en', 'languagefallback':1,
                  'format':'json', 'redirects':'no'}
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


def load_audit_candidates(path):
    """An attribute-only audit can supply evidence without importing polygons."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or data.get('status') == 'error' or not isinstance(data.get('gkz_candidates'), list):
        raise ValueError('Unsupported catchment audit report')
    candidates = data['gkz_candidates']
    if any(not isinstance(c, dict) or not isinstance(c.get('river_id'), str) or
           not re.fullmatch(r'[QRW][1-9][0-9]*', c['river_id']) for c in candidates):
        raise ValueError('Invalid audit candidate identity')
    return candidates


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


def fetch_statement_owners(values, property_id, session=None):
    """Look up items carrying these external IDs, including deprecated claims."""
    if property_id not in {'P3866', 'P402', 'P10689'}:
        raise ValueError('Unsupported ownership property')
    session = session or requests.Session()
    values = sorted(set(values))
    result = {}
    for offset in range(0, len(values), 50):
        batch = values[offset:offset + 50]
        query = ('SELECT DISTINCT ?item ?code WHERE { VALUES ?code { ' +
                 ' '.join(json.dumps(value) for value in batch) +
                 f' }} ?item <http://www.wikidata.org/prop/{property_id}>/'
                 f'<http://www.wikidata.org/prop/statement/{property_id}> ?code . }}')
        data = _read_json(session, QUERY, {'query': query, 'format': 'json'})
        bindings = data.get('results', {}).get('bindings')
        if not isinstance(bindings, list):
            raise ValueError(f'Incomplete Wikidata ownership response for {property_id}')
        for binding in bindings:
            code = binding.get('code', {}).get('value')
            item = binding.get('item', {}).get('value', '')
            if code not in batch or not re.fullmatch(r'http://www.wikidata.org/entity/Q[1-9][0-9]*', item):
                raise ValueError(f'Invalid Wikidata ownership binding for {property_id}')
            result.setdefault(code, set()).add(item.rsplit('/', 1)[1])
    return result


def fetch_code_owners(codes, session=None):
    """P3866 is distinct-valued: also check assignments on other items."""
    codes = set(codes)
    if any(not isinstance(code, str) or not GKZ.fullmatch(code) for code in codes):
        raise ValueError('Invalid LAWA code')
    return fetch_statement_owners(codes, 'P3866', session)


def _redirect_identity(candidate, assignments, canonical_codes, owners, entities, redirects):
    qid, code = candidate.get('wikidata_id'), candidate.get('gkz', '')
    target = canonical(qid, redirects)
    related = {qid, *owners.get(code, set()), *candidate.get('osm_wikidata_ids', [])}
    related.update(assignments.get(code, set()))
    changes = {item: canonical(item, redirects) for item in sorted(related, key=str)
               if canonical(item, redirects) and canonical(item, redirects) != item}
    codes = canonical_codes.get(target, set())
    entity = entities.get(target, {})
    claims = entity.get('claims', {}).get(PROPERTY, []) if isinstance(entity.get('claims'), dict) else None
    same_identity = bool(target and changes and {canonical(item, redirects) for item in related} == {target})
    # A redirect is not permission to alter P3866 or bypass other evidence problems.
    warning = (same_identity and codes == {code}
               and (_confirmed(candidate) or (candidate.get('reason') == 'conflicting_osm_wikidata_identity'
                    and _confirmed({**candidate, 'confirmation': 'confirmed'})))
               and entity.get('id') == target and 'missing' not in entity and 'redirect' not in entity
               and isinstance(claims, list)
               and all(isinstance(claim, dict) and claim.get('rank') != 'deprecated'
                       and claim.get('mainsnak', {}).get('snaktype') == 'value'
                       and claim.get('mainsnak', {}).get('datavalue', {}).get('value') == code for claim in claims))
    return target, changes, warning


def review_candidates(candidates, entities, owners, checked_at=None, *, redirects=None):
    checked_at = checked_at or date.today().isoformat()
    redirects = redirects or {}
    # Aggregate conflicts across imports before considering any statement.
    by_qid, by_code, canonical_codes = {}, {}, {}
    for c in candidates:
        qid, code = c.get('wikidata_id'), c.get('gkz')
        if isinstance(qid, str) and QID.fullmatch(qid) and code:
            by_qid.setdefault(qid, set()).add(code)
            by_code.setdefault(code, set()).add(qid)
            canonical_codes.setdefault(canonical(qid, redirects), set()).add(code)
    rows, lines, emitted = [], [], set()
    for c in candidates:
        qid, code = c.get('wikidata_id'), c.get('gkz', '')
        target, changes, redirect_warning = _redirect_identity(c, by_code, canonical_codes, owners, entities, redirects)
        row = {'river_id':c['river_id'], 'name':c.get('name', ''), 'wikidata_id':qid or '', 'gkz':code,
               'existing_values':'', 'status':'review', 'reason':c.get('reason', ''),
               'osm_objects':';'.join(c.get('osm_objects', [])),
               'official_name':c.get('official', {}).get('gew_name') or '',
               'source_url':c.get('source', {}).get('record_url') or c.get('source', {}).get('url', ''),
               'source_retrieved':c.get('source', {}).get('retrieved', ''), 'checked_at':checked_at,
               'code_owners':';'.join(sorted(owners.get(code, set()))),
               'explanation':'', 'action':'', 'code_owner_details':'',
               'osm_codes':';'.join(c.get('osm_codes', [])),
               'official_gkz':c.get('official', {}).get('gkz') or '',
               'official_gwz':c.get('official', {}).get('gwz') or '',
               'official_section':c.get('official', {}).get('gew_abschn') or '',
               'official_object_id':c.get('official', {}).get('objectid') or '',
               'active_values':'', 'wikidata_values_available':False,
               'canonical_wikidata_id':target or '',
               'wikidata_redirects':json.dumps(changes, ensure_ascii=False) if changes else '',
               'osm_replacements':json.dumps(osm_replacements(c.get('osm_wikidata_tags', []), redirects), ensure_ascii=False)}
        # Even a blocked duplicate-code row must show the target's own values.
        entity = entities.get(qid, {})
        current = entity.get('claims', {})
        if isinstance(current, dict) and isinstance(current.get(PROPERTY, []), list):
            row['wikidata_values_available'] = bool(entity.get('id') == qid and 'missing' not in entity and 'redirect' not in entity and 'claims' in entity)
            row['active_values'] = ';'.join(str(statement.get('mainsnak', {}).get('datavalue', {}).get('value', '<unknown/no value>'))
                                           for statement in current.get(PROPERTY, []) if statement.get('rank') != 'deprecated')
            row['existing_values'] = ';'.join(str(s.get('mainsnak', {}).get('datavalue', {}).get('value', '<unknown/no value>'))
                                               for s in current.get(PROPERTY, []))
        if not isinstance(qid, str) or not QID.fullmatch(qid):
            row.update(status='no_wikidata', reason='no_valid_wikidata_identity')
        elif redirect_warning:
            row.update(status='warning', reason='wikidata_redirect')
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


def _label(entity, qid):
    labels = entity.get('labels', {})
    return labels.get('de', labels.get('en', {})).get('value') or qid


def _claims(entity):
    return entity.get('claims', {}).get(PROPERTY, []) if isinstance(entity.get('claims'), dict) else []


def fetch_official_names(names, session=None):
    """Look up names only for diagnostics, never as export confirmation."""
    session = session or requests.Session()
    names = sorted({name for name in names if isinstance(name, str) and 0 < len(name) <= 200 and not any(ord(c) < 32 for c in name)})
    features = []
    for offset in range(0, len(names), 20):
        batch = names[offset:offset + 20]
        literals = ','.join("'" + name.replace("'", "''") + "'" for name in batch)
        seen = set()
        for page in range(100):
            response = session.get(NLWKN + '/query', params={
                'f':'json', 'where':f'gew_name IN ({literals})',
                'outFields':'objectid,gkz,gwz,gew_name', 'returnGeometry':'false',
                'orderByFields':'objectid', 'resultOffset':page * 1000, 'resultRecordCount':1000,
            }, timeout=30)
            response.raise_for_status()
            data = response.json()
            if data.get('error') or not isinstance(data.get('features'), list):
                raise ValueError('Amtliche Namensabfrage fehlgeschlagen')
            for feature in data['features']:
                attributes = feature.get('attributes', {})
                ident = attributes.get('objectid')
                if not isinstance(ident, int) or ident in seen:
                    raise ValueError('Amtliche Namensabfrage liefert ungültige oder doppelte IDs')
                seen.add(ident)
                features.append({'properties':attributes})
            if not data.get('exceededTransferLimit') and len(data['features']) < 1000:
                break
        else:
            raise ValueError('Amtliche Namensabfrage überschreitet Seitenlimit')
    return {'source':{'name':'NLWKN', 'url':NLWKN, 'license':'Datenlizenz Deutschland – Namensnennung 2.0',
                      'retrieved':date.today().isoformat()}, 'features':features}


REASONS = {
    'wikidata_redirect':'Die unterschiedlichen Wikidata-IDs führen nach bestätigter Weiterleitung auf dasselbe Item.',
    'same_value_already_present':'Die bestätigte Kennzahl ist an diesem Item bereits vorhanden.',
    'confirmed_missing':'Die bestätigte Kennzahl fehlt; Ergänzung ist vorbereitet.',
    'code_already_assigned_to_other_wikidata_item':'Dieselbe Kennzahl steht auch an anderen Wikidata-Items. Das beweist keinen Fehler am betrachteten Gewässer.',
    'conflicting_import_assignments':'Die importierten Zuordnungen widersprechen sich; zuerst die OSM-/Gewässerzuordnung prüfen.',
    'existing_different_unknown_or_deprecated_statement':'Am Item steht eine abweichende, unbekannte oder veraltete P3866-Aussage.',
    'official_name_mismatch':'Amtlicher Gewässername und Diagrammname weichen ab; keine automatische Gleichsetzung.',
    'official_code_missing':'Im verwendeten amtlichen Abruf fehlt ein Datensatz für diese Kennzahl.',
    'ambiguous_official_code':'Mehrere amtliche Datensätze tragen dieselbe Gebietskennzahl.',
    'official_watercourse_code_mismatch':'Die amtliche Gewässerkennzahl gwz stimmt nicht mit der vorgeschlagenen Nummer überein.',
    'missing_or_conflicting_osm_code':'An den zugeordneten OSM-Objekten fehlt eine eindeutige ref:fgkz.',
    'conflicting_osm_wikidata_identity':'Die Wikidata-Tags der zugeordneten OSM-Objekte widersprechen der Gewässer-ID.',
    'missing_source_or_retrieval_date':'Quellenangaben oder ein gültiges Abrufdatum fehlen.',
    'unsupported_official_source':'Für diese Quelle gibt es noch keine bestätigende Belegprüfung.',
    'missing_official_object_identity':'Die amtliche Datensatz-ID fehlt.',
    'legacy_import_requires_reimport':'Alter Import ohne Kennzahlbelege; einmal erneut aus den Rohdaten importieren.',
    'no_unique_named_whole_watercourse_record':'Ältere Belegprüfung hat den amtlichen Datensatz verworfen; erneut importieren, damit die aktuelle Prüfung ihn bewertet.',
    'no_valid_wikidata_identity':'Keine Wikidata-ID zugeordnet; keine bestehende Aussage kann ergänzt werden.',
    'missing_redirected_or_incomplete_entity':'Wikidata-Item fehlt, ist weitergeleitet oder wurde unvollständig geliefert.',
    'already_exported_from_another_import':'Dieselbe Ergänzung wurde bereits aus einem anderen Import vorbereitet.',
    'unconfirmed_evidence':'Die gespeicherten Belege reichen für eine bestätigte Zuordnung nicht aus.',
}


def explain_rows(rows, candidates, entities, official=None, official_error='', redirects=None):
    """Add actionable diagnostics. Name-only evidence is explicitly unverified."""
    from .gkz_diagnostics import classify
    redirects = redirects or {}
    related = {}
    for candidate in candidates:
        if candidate.get('wikidata_id'):
            related.setdefault(candidate.get('gkz', ''), set()).add(candidate['wikidata_id'])
    confirmed = {}
    for candidate in candidates:
        qid = candidate.get('wikidata_id')
        if qid and _confirmed(candidate):
            confirmed.setdefault(qid, []).append(candidate)
    for row in rows:
        qid, code = row['wikidata_id'], row['gkz']
        row.update(conflict_categories='', priority='', diagnostic_details='')
        row['explanation'] = REASONS.get(row['reason'], 'Zuordnung und Quellen prüfen: ' + str(row['reason']))
        if row['status'] in {'existing', 'duplicate'}:
            row['action'] = 'Keine Ergänzung nötig.'
        elif row['status'] == 'ready':
            row['action'] = 'Prüfen und die vorbereitete QuickStatements-Ergänzung importieren.'
        elif row['reason'] in {'legacy_import_requires_reimport', 'no_unique_named_whole_watercourse_record'}:
            row['action'] = 'Einzugsgebiet erneut importieren; kein PBF-Neubuild nötig.'
        elif row['reason'] == 'official_name_mismatch':
            row['action'] = f'Diagrammname {row["name"]!r} mit amtlichem Namen {row["official_name"]!r} vergleichen.'
        elif row['reason'] == 'existing_different_unknown_or_deprecated_statement':
            row['action'] = f'P3866 an https://www.wikidata.org/wiki/{qid} anhand des amtlichen Belegs prüfen; bestätigter Wert: {code}.'
        else:
            row['action'] = 'Die aufgeführten Zuordnungen und Belege prüfen; keine automatische Korrektur.'
        details = []
        for owner in filter(None, row['code_owners'].split(';')):
            entity = entities.get(owner, {})
            available = entity.get('id') == owner and 'missing' not in entity and 'redirect' not in entity
            claims = _claims(entity) if available else []
            matching = [s for s in claims if s.get('mainsnak', {}).get('datavalue', {}).get('value') == code]
            detail = {'wikidata_id':owner, 'name':_label(entity, owner),
                      'url':f'https://www.wikidata.org/wiki/{owner}#P3866',
                      'statement_ids':[s.get('id', '') for s in matching],
                      'ranks':[s.get('rank', 'normal') for s in matching],
                      'current_values':[{'value':s.get('mainsnak', {}).get('datavalue', {}).get('value'),
                                         'rank':s.get('rank', 'normal')} for s in claims],
                      'currently_present':bool(matching), 'suggestions':[]}
            alternatives = {c['gkz']:c for c in confirmed.get(owner, []) if c['gkz'] != code}
            if len(alternatives) == 1:
                alternative = next(iter(alternatives.values()))
                detail['suggestions'].append({'value':alternative['gkz'], 'verified':True,
                    'url':alternative['source']['record_url'], 'retrieved':alternative['source']['retrieved']})
            elif official and _source_valid(official.get('source', {})) and official['source'].get('url') == NLWKN:
                for feature in official.get('features', []):
                    p = feature.get('properties', {})
                    value = p.get('gwz')
                    if (isinstance(value, str) and GKZ.fullmatch(value) and value != code and p.get('gkz') == value and
                            _name(p.get('gew_name')) == _name(detail['name']) and isinstance(p.get('objectid'), int)):
                        url = NLWKN + '/query?' + urlencode({'f':'json', 'objectIds':str(p['objectid']),
                                                             'outFields':'*', 'returnGeometry':'false'})
                        suggestion = {'value':value, 'verified':False, 'url':url,
                                      'retrieved':official['source']['retrieved']}
                        if suggestion not in detail['suggestions']:
                            detail['suggestions'].append(suggestion)
            active_values = {s.get('mainsnak', {}).get('datavalue', {}).get('value') for s in claims
                             if s.get('rank') != 'deprecated' and isinstance(s.get('mainsnak', {}).get('datavalue', {}).get('value'), str)}
            for suggestion in detail['suggestions']:
                suggestion['already_present'] = suggestion['value'] in active_values
            if owner != qid and matching and all(s.get('rank') == 'deprecated' for s in matching):
                detail['action'] = f'{detail["name"]} ({owner}): {code} steht nur in veralteten Aussagen (deprecated); kein aktueller Kennzahlkonflikt daraus ableitbar.'
                present = [s['value'] for s in detail['suggestions'] if s['already_present']]
                if present:
                    detail['action'] += f' Ersatzwert {", ".join(present)} bereits vorhanden; keine erneute Korrektur vorgeschlagen.'
            elif owner != qid and matching:
                if len(detail['suggestions']) == 1:
                    suggestion = detail['suggestions'][0]
                    certainty = 'Belegte alternative Zuordnung' if suggestion['verified'] else 'Amtlicher Namenstreffer; Identität vor Änderung prüfen'
                    if suggestion['already_present']:
                        detail['action'] = f'{detail["name"]} ({owner}): Ersatzwert {suggestion["value"]} bereits vorhanden; die zusätzliche aktive Aussage P3866={code} prüfen. {certainty}.'
                    else:
                        detail['action'] = f'{detail["name"]} ({owner}): P3866 {code} → {suggestion["value"]}. {certainty}.' if suggestion['verified'] else f'{detail["name"]} ({owner}): unbestätigter Namenstreffer {suggestion["value"]}; vorhandene Kennzahl {code} und Identität prüfen, keinen Wertwechsel daraus ableiten.'
                else:
                    detail['action'] = f'P3866={code} an {detail["name"]} ({owner}) prüfen; kein eindeutiger Ersatzwert belegt.'
            elif not available:
                detail['action'] = 'Das Item fehlt, ist weitergeleitet oder wurde unvollständig geliefert; keine Korrektur ableitbar.'
            elif not matching:
                detail['action'] = 'Query Service nennt dieses Item, aber die aktuelle Item-Abfrage bestätigt diese Aussage nicht; möglicherweise verzögerter Index.'
            else:
                if any(c['gkz'] == code for c in confirmed.get(owner, [])):
                    detail['action'] = 'Die Kennzahl am betrachteten Item entspricht dem amtlichen Beleg; keine Änderung daran vorgeschlagen.'
                else:
                    detail['action'] = 'Die Kennzahl steht an diesem Item; ihre Zuordnung vor einer Änderung prüfen.'
            details.append(detail)
        row['code_owner_details'] = json.dumps(details, ensure_ascii=False) if details else ''
        if row['reason'] == 'code_already_assigned_to_other_wikidata_item':
            row['action'] = ' '.join(d['action'] for d in details)
        if row['status'] in {'conflict', 'review', 'unavailable', 'warning'}:
            diagnosis = classify(row, entities, related.get(code, set()) | set(filter(None, row['code_owners'].split(';'))), redirects)
            row.update(conflict_categories=diagnosis['categories'], priority=diagnosis['priority'], diagnostic_details=json.dumps(diagnosis['findings'], ensure_ascii=False))
        changes = json.loads(row.get('wikidata_redirects') or '{}')
        if changes:
            arrows = '; '.join(f'{old} → {target}' for old, target in sorted(changes.items()))
            note = 'Bestätigte Wikidata-Weiterleitung: ' + arrows + '.'
            row['explanation'] += ' ' + note
            proposals = json.loads(row.get('osm_replacements') or '[]')
            action = ' '.join(f'OSM-{p["object_type"]} {p["osm_id"]}: wikidata={p["old_value"]} durch wikidata={p["new_value"]} ersetzen.' for p in proposals)
            if not action:
                action = 'OSM-Verweise auf die weitergeleiteten IDs prüfen und gegebenenfalls durch das angegebene Weiterleitungsziel ersetzen.'
            action += ' Danach die lokalen Gewässerdaten aktualisieren und den GKZ-Abgleich erneut ausführen; aus diesem Hinweis entsteht keine QuickStatements-Änderung.'
            row['action'] = action if row['status'] == 'warning' else row['action'] + ' ' + action
        if official_error and row['status'] == 'conflict':
            row['explanation'] += ' Zusätzliche amtliche Namenstreffer konnten nicht geladen werden: ' + official_error
    return rows


def _conflict_row_report(rows):
    def escape(text):
        return html.escape(str(text)).replace('|', '\\|').replace('\n', ' ')
    lines = ['# GKZ-Prüfbericht', '',
             'Korrekturvorschläge sind ausschließlich zur manuellen Prüfung. Die QuickStatements-Datei enthält weiterhin nur bestätigte Ergänzungen.', '']
    issues = [r for r in rows if r['status'] in {'conflict', 'review', 'unavailable', 'warning'}]
    if not issues:
        lines.extend(['Keine blockierenden Konflikte oder ungeklärten Belege gemeldet.', ''])
    for row in issues:
        lines.extend([f'### {escape(row["name"] or row["river_id"])} — {escape(row["gkz"] or "Kennzahl fehlt")}', '',
                      f'Status: `{row["status"]}` · {escape(row["explanation"])}', ''])
        if QID.fullmatch(row['wikidata_id']):
            lines.extend([f'Betrachtetes Item: [{row["wikidata_id"]}](https://www.wikidata.org/wiki/{row["wikidata_id"]}#P3866). '
                          f'Aktuelle P3866-Werte: {escape(row["existing_values"] or "keine geliefert")}.', ''])
        active = (row.get('active_values') or 'keine aktive Aussage') if row.get('wikidata_values_available') else 'nicht vollständig verfügbar'
        evidence = [('OSM-Kennzahl ref:fgkz', row.get('osm_codes') or 'keine gespeichert'),
                    ('Vorgeschlagene Kennzahl', row['gkz'] or 'keine'),
                    ('Aktive Wikidata-Kennzahlen P3866', active),
                    ('Amtlicher Gewässername', row['official_name'] or 'nicht gespeichert'),
                    ('Amtliche Gebietskennzahl gkz', row.get('official_gkz') or 'nicht gespeichert'),
                    ('Amtliche Gewässerkennzahl gwz', row.get('official_gwz') or 'nicht gespeichert'),
                    ('Amtlicher Abschnitt gew_abschn', row.get('official_section') or 'nicht angegeben / nicht gespeichert'),
                    ('Amtliche Datensatz-ID objectid', row.get('official_object_id') or 'nicht gespeichert'),
                    ('Abrufdatum des Belegs', row['source_retrieved'] or 'nicht gespeichert')]
        lines.extend(['| Angabe | Gespeicherter / aktuell abgefragter Wert |', '| --- | --- |'])
        lines.extend(f'| {label} | {escape(value)} |' for label, value in evidence)
        lines.append('')
        if row['source_url']:
            # Imported record URLs are reconstructed and validated for confirmed evidence.
            lines.extend([f'Amtlicher Beleg: {escape(row["source_url"])} · Abruf {escape(row["source_retrieved"])}.', ''])
        if row.get('osm_objects'):
            lines.extend(['OSM-Prüfobjekte: ' + ', '.join(f'[{key}](https://www.openstreetmap.org/{key})' for key in row['osm_objects'].split(';') if re.fullmatch(r'(way|relation)/[1-9][0-9]*', key)), ''])
        for finding in json.loads(row.get('diagnostic_details') or '[]'):
            from .gkz_diagnostics import CATEGORIES
            lines.extend([f'**{CATEGORIES[finding["category"]][0]}:** {escape(finding["evidence"])}', '', escape(finding['action']), ''])
        lines.extend([escape(row['action']), ''])
        for detail in json.loads(row['code_owner_details'] or '[]'):
            lines.extend([f'- [{escape(detail["name"])} ({detail["wikidata_id"]})]({detail["url"]}): {escape(detail["action"])}'])
            if detail['statement_ids']:
                lines.append('  Aussage-IDs: ' + escape('; '.join(detail['statement_ids'])) + '. Rang: ' + escape('; '.join(detail['ranks'])) + '.')
            lines.append('  Alle aktuellen P3866-Aussagen: ' + escape('; '.join(f'{v["value"]} ({v["rank"]})' for v in detail['current_values'])) + '.')
            for suggestion in detail['suggestions']:
                lines.append(f'  Amtlicher Ersatzwert: **{suggestion["value"]}** · [Datensatz]({suggestion["url"]}) · Abruf {suggestion["retrieved"]}. '
                             + ('Zuordnung durch gespeicherte OSM-/amtliche Belege bestätigt.' if suggestion['verified'] else 'Nur Namenstreffer, noch keine bestätigte Item-Zuordnung.'))
        lines.append('')
    return '\n'.join(lines)


def fetch_redirects(entities, session=None, maxlag=None):
    """Resolve missing IDs for diagnostics only, without replacing export entities."""
    session = session or requests.Session()
    ids = sorted(qid for qid, entity in entities.items() if 'missing' in entity)
    redirects = {}
    for offset in range(0, len(ids), 50):
        batch = ids[offset:offset + 50]
        params = {'action':'wbgetentities', 'ids':'|'.join(batch), 'props':'info', 'redirects':'yes', 'format':'json'}
        if maxlag is not None:
            params['maxlag'] = maxlag
        data = _read_json(session, API, params)
        if not isinstance(data.get('entities'), dict):
            raise ValueError('Incomplete Wikidata redirect response')
        for qid in batch:
            entity = data['entities'].get(qid)
            if not isinstance(entity, dict):
                raise ValueError(f'Incomplete Wikidata redirect response for {qid}')
            target = entity.get('id')
            if 'missing' not in entity and isinstance(target, str) and QID.fullmatch(target) and target != qid:
                redirects[qid] = target
    return redirects


def conflict_report(rows):
    """Group blocked rows by code; hypotheses never change export status."""
    from .gkz_diagnostics import CATEGORIES
    groups = {}
    for row in rows:
        if row['status'] in {'conflict', 'review', 'unavailable', 'warning'}:
            groups.setdefault(row['gkz'] or 'Kennzahl fehlt', []).append(row)
    lines = ['# GKZ-Prüfbericht', '', 'Kategorien sind Prüfhinweise, keine bewiesenen Fehler. Die QuickStatements-Freigabe bleibt unverändert konservativ.', '',
             f'{sum(map(len, groups.values()))} Prüfzeilen in {len(groups)} GKZ-Gruppen.', '']
    ordered = sorted(groups.items(), key=lambda pair: (min(r.get('priority') or 'P2' for r in pair[1]), pair[0]))
    for code, group in ordered:
        priority = min(r.get('priority') or 'P2' for r in group)
        categories = {c for r in group for c in r.get('conflict_categories', '').split(';') if c in CATEGORIES}
        lines.extend([f'## {priority} · GKZ {html.escape(code)}', '', ', '.join(CATEGORIES[c][0] for c in sorted(categories)), ''])
        report = _conflict_row_report(group)
        start = report.find('### ')
        if start >= 0:
            lines.append(report[start:])
    if not groups:
        lines.append('Keine blockierenden Konflikte oder ungeklärten Belege gemeldet.')
    return '\n'.join(lines)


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
    parser.add_argument('--output', type=Path, help='Buildordner mit importierten Einzugsgebieten; Standard: BUILD_OUTPUT')
    parser.add_argument('--review', type=Path, default=Path('gkz-review.csv'))
    parser.add_argument('--quickstatements', type=Path, default=Path('gkz.qs'))
    parser.add_argument('--relations-review', type=Path, help='P402-Prüftabelle; Standard: <review>.relations.csv')
    parser.add_argument('--conflicts', type=Path, help='lesbarer Prüfbericht; Standard: <review>.conflicts.md')
    parser.add_argument('--official-input', type=Path, help='gespeicherter NLWKN-Rohabruf für Ersatzwert-Vorschläge; sonst amtliche Namensabfrage')
    parser.add_argument('--audit', type=Path, help='GKZ-Prüfbericht aus --all --audit-only statt importierter Polygone verwenden')
    parser.add_argument('--maxlag', type=int, help='für unbeaufsichtigte Läufe empfohlen: --maxlag 5; interaktiv ohne Lag-Sperre')
    args = parser.parse_args()
    try:
        build_root = args.output
        args.output = export_site(build_root)
        output_root = build_root.resolve() if build_root is not None else args.output
        report_path = args.conflicts or args.review.with_suffix('.conflicts.md')
        relations_path = args.relations_review or args.review.with_suffix('.relations.csv')
        destinations = [p.resolve() for p in (args.review, args.quickstatements, report_path, relations_path)]
        if len(set(destinations)) != len(destinations) or any(p.is_relative_to(output_root) for p in destinations):
            raise ValueError('Exportdateien müssen verschieden sein und außerhalb des Buildordners liegen')
        if args.official_input and args.official_input.resolve() in destinations:
            raise ValueError('Die amtliche Quelldatei darf nicht überschrieben werden')
        if args.audit and args.audit.resolve() in destinations:
            raise ValueError('Der Auditbericht darf nicht überschrieben werden')
        candidates = load_audit_candidates(args.audit) if args.audit else load_candidates(args.output)
        enrich_osm_tags([c for c in candidates if not c.get('wikidata_id')
                        or c.get('reason') == 'conflicting_osm_wikidata_identity'], args.output)
        ids = {qid for c in candidates for qid in [c.get('wikidata_id'), *c.get('osm_wikidata_ids', [])]
               if isinstance(qid, str) and QID.fullmatch(qid)}
        entities = fetch_entities(ids, maxlag=args.maxlag) if args.maxlag is not None else fetch_entities(ids)
        owners = fetch_code_owners({c['gkz'] for c in candidates if _confirmed(c)})
        additional_ids = set().union(*owners.values()) - ids if owners else set()
        if additional_ids:
            additional = fetch_entities(additional_ids, maxlag=args.maxlag) if args.maxlag is not None else fetch_entities(additional_ids)
            entities.update(additional)
        redirects = fetch_redirects(entities, maxlag=args.maxlag)
        if redirects:
            enrich_osm_tags([c for c in candidates if c.get('wikidata_id') in redirects
                            or any(qid in redirects for qid in c.get('osm_wikidata_ids', []))], args.output)
            extra_ids = {qid for c in candidates for qid in c.get('osm_wikidata_ids', [])
                         if isinstance(qid, str) and QID.fullmatch(qid)} - set(entities)
            if extra_ids:
                extra = fetch_entities(extra_ids, maxlag=args.maxlag)
                entities.update(extra)
                redirects.update(fetch_redirects(extra, maxlag=args.maxlag))
        targets = set(redirects.values()) - set(entities)
        if targets:
            entities.update(fetch_entities(targets, maxlag=args.maxlag))
        from . import wikidata_relations
        relation_targets = wikidata_relations.targets(candidates, args.output)
        relation_ids = {rid for t in relation_targets if not t['relation_reason']
                        and isinstance(t.get('wikidata_id'), str) and QID.fullmatch(t['wikidata_id'])
                        for rid in t['relation_ids']}
        relation_owners = wikidata_relations.fetch_owners(relation_ids) if relation_ids else {}
        extra_owner_ids = {qid for values in relation_owners.values() for qid in values} - set(entities)
        if extra_owner_ids:
            extra = fetch_entities(extra_owner_ids, maxlag=args.maxlag)
            entities.update(extra)
            redirects.update(fetch_redirects(extra, maxlag=args.maxlag))
            extra_targets = set(redirects.values()) - set(entities)
            if extra_targets:
                entities.update(fetch_entities(extra_targets, maxlag=args.maxlag))
        relation_rows, relation_statements = wikidata_relations.review(relation_targets, entities, relation_owners, redirects=redirects)
        rows, statements = review_candidates(candidates, entities, owners, redirects=redirects)
        statements += relation_statements
        foreign_ids = {owner for row in rows if row['status'] == 'conflict'
                       for owner in row['code_owners'].split(';') if owner and owner != row['wikidata_id']}
        official, official_error = None, ''
        if foreign_ids:
            try:
                if args.official_input:
                    official = json.loads(args.official_input.read_text(encoding='utf-8'))
                    if not isinstance(official, dict) or not isinstance(official.get('features'), list) or not _source_valid(official.get('source', {})) or official['source'].get('url') != NLWKN:
                        raise ValueError('Amtliche Quelldatei benötigt gültige NLWKN-Quellenangaben und Abrufdatum')
                else:
                    official = fetch_official_names({_label(entities.get(qid, {}), qid) for qid in foreign_ids})
            except (OSError, ValueError, requests.RequestException) as error:
                official_error = str(error)
                print(f'Hinweis: Zusätzliche amtliche Vorschläge fehlen: {error}', file=sys.stderr)
        explain_rows(rows, candidates, entities, official, official_error, redirects)
        _write(relations_path, wikidata_relations.review_csv(relation_rows))
        _write(args.review, review_csv(rows))
        _write(args.quickstatements, statements)
        _write(report_path, conflict_report(rows))
        counts = {status:sum(r['status'] == status for r in rows) for status in sorted({r['status'] for r in rows})}
        print('GKZ-Prüfung: ' + ', '.join(f'{k}={v}' for k, v in counts.items()))
        relation_counts = {status:sum(r['status'] == status for r in relation_rows) for status in sorted({r['status'] for r in relation_rows})}
        print('OSM-Relationsprüfung (P402): ' + ', '.join(f'{k}={v}' for k, v in relation_counts.items()))
        print(f'Relationsprüftabelle: {relations_path.resolve()}')
        print(f'Prüftabelle: {args.review.resolve()}')
        print(f'Prüfbericht: {report_path.resolve()}')
        print(f'QuickStatements: {args.quickstatements.resolve()} ({len(statements.splitlines())} Ergänzungen; keine Wikidata-Schreibzugriffe)')
        for row in [r for r in rows if r['status'] == 'conflict'][:5]:
            print(f'Konflikt {row["name"] or row["river_id"]} ({row["wikidata_id"]}): {row["action"]}')
    except (OSError, ValueError, TypeError, KeyError, requests.RequestException) as error:
        parser.exit(1, f'Fehler: {error}\n')


if __name__ == '__main__':
    main()
